"""Scan services for the backup runtime."""
from . import filesystem
from . import formatting
from . import jobs
from . import network
from . import persistence
from . import queries
from . import rules
from alaeh_backup import state
from pathlib import Path
import drivecopies
import hashlib
import os
import remote
import time

SCAN_TICK = 0.25                         # seconds between progress reports while a scan runs


def scan_summary():
    """One sentence on where things stand after a scan, so it is clear whether anything is left to do."""
    ds = state.SETTINGS["destinations"]
    with state.LOCK:
        fl = list(state.INDEX.values())
    pend = [f for f in fl if queries.is_pending(f, ds)]
    away = sum(1 for f in fl if f.get("stale") and f["selected"] and queries.status(f, ds) != "backed_up")
    review = sum(1 for f in fl if not f.get("reviewed", True))
    chosen = sum(1 for f in fl if f["selected"])
    more = f" {review:,} new files are waiting for your review." if review else ""
    gone = f" {away:,} chosen files are on a PC that cannot be reached right now." if away else ""
    if pend:
        return f"{len(pend):,} files ({formatting.fmt(sum(f['size'] for f in pend))}) are waiting to back up." + gone + more
    if chosen:
        if away:
            return (gone + more).strip()
        return ("Everything chosen is backed up." + more) if review else "Everything is backed up. Nothing new or changed."
    return more.strip() or "Nothing is chosen for backup yet."

def _dir_key(path):
    return os.path.normcase(str(path).rstrip("\\/")) + os.sep

def skipped_dirs():
    """Folders the user skipped as a whole. Files that appear inside them later stay skipped."""
    return tuple(_dir_key(p) for p in state.META.get("skipped_dirs", []))

def in_skipped(path, rules_):
    return bool(rules_) and os.path.normcase(path).startswith(rules_)

def set_dir_rule(prefix, skip):
    """Remember a whole-folder choice. Backing a folder up again lifts the rule for it and every folder inside it."""
    key = _dir_key(prefix)
    cur = [p for p in state.META.get("skipped_dirs", []) if not _dir_key(p).startswith(key)]
    if skip and not any(key.startswith(_dir_key(p)) for p in cur):
        cur.append(str(prefix).rstrip("\\/"))
    state.META["skipped_dirs"] = cur
    persistence.write_json("meta.json", state.META)

def scan_total(expected, count):
    """The total a running scan measures itself against. The last scan's count is only a guess: with no last scan there
    is nothing to show a percent of (0: the bar sweeps and the count is shown), and a scan that has already found more
    than last time is given room ahead, so it never sits at 99% saying "almost done" while it is still going."""
    if expected <= 0:
        return 0
    return expected if count < expected else int(count * 1.15) + 1

class _Scan:
    """One scan run: walks the local folders and paired PCs, then merges the result into the file list."""

    def __init__(self, srcs):
        self.srcs = srcs
        self.match = rules.compile_rules(rules.rules())
        self.skip_rules = skipped_dirs()
        self.maxb = int(state.SETTINGS["max_size_mb"]) * 1048576
        self.skipdirs = {os.path.normcase(os.path.abspath(d)) for d in state.SETTINGS["destinations"]}
        self.auto = state.SETTINGS.get("new_files") == "include"
        self.expected = int(state.META.get("last_scan_count") or len(state.INDEX) or 0)
        self.new, self.keep_src, self.failed = {}, set(), []
        self.reached = set(srcs)
        self.moved = set()
        self.count = 0
        self._tick = time.monotonic()

    def progress(self, where):
        """Report by time, not count, so small scans move the bar too."""
        now = time.monotonic()
        if now - self._tick >= SCAN_TICK:
            self._tick = now
            jobs.job_progress(self.count, total=scan_total(self.expected, self.count), message=f"Scanned {self.count:,} files...",
                              current=where, files_done=self.count)

    def record(self, i, p, src, label, rel, size, mtime, old, **extra):
        keep = bool(old and old.get("backed"))                 # a backed-up file keeps the label and path its copy is filed under
        barred = not old and in_skipped(p, self.skip_rules)    # new inside a skipped folder: stays skipped
        return {"id": i, "path": p, "src": src, "label": old["label"] if keep else label, "rel": old["rel"] if keep else rel,
                "size": size, "mtime": mtime, **extra,
                "selected": old["selected"] if old else int(self.auto and not barred),
                "reviewed": old.get("reviewed", True) if old else (self.auto or barred),
                "backed": old.get("backed", {}) if old else {}}

    def is_skipped_name(self, name, rel):
        return self.match(name.lower(), rel.replace(os.sep, "/").lower())

    def unique_id(self, p):
        i = filesystem.fid_of(p)
        while i in self.new and self.new[i]["path"] != p:     # two paths with the same short id
            i = hashlib.sha1((i + p).encode("utf8", "surrogatepass")).hexdigest()[:12]
        return i

    def walk_local(self, src, label):
        stack, seen = [(src, "")], 0
        while stack:
            jobs.check_cancel()
            dp, reld = stack.pop()
            try:
                it = os.scandir(dp)
            except OSError:
                self.failed.append(os.path.normcase(dp))      # unreadable: its old records are kept
                continue
            with it:
                for e in it:
                    seen += 1
                    if seen % 1000 == 0:
                        jobs.check_cancel()
                    rel = reld + os.sep + e.name if reld else e.name
                    entry = self.visit(e, rel, stack)
                    if entry:
                        self.add_local(e.path, src, label, rel, entry)
                        if self.count % 16 == 0:
                            self.progress(dp)

    def visit(self, e, rel, stack):
        """Queue a folder, or return the stat of a file worth recording."""
        try:
            if e.is_dir(follow_symlinks=False):
                junction = getattr(e, "is_junction", lambda: False)()
                if not junction and not self.is_skipped_name(e.name, rel) and os.path.normcase(os.path.abspath(e.path)) not in self.skipdirs:
                    stack.append((e.path, rel))
                return None
            if self.is_skipped_name(e.name, rel) or e.is_symlink():    # a link could pull another file's content into the backup
                return None
            st = e.stat()
        except OSError:
            return None
        return None if self.maxb and st.st_size > self.maxb else st

    def add_local(self, p, src, label, rel, st):
        i = self.unique_id(p)
        if i in self.new:
            return                                         # same file under two overlapping folders: the first wins
        self.new[i] = self.record(i, p, src, label, rel, st.st_size, st.st_mtime, state.INDEX.get(i), atime=st.st_atime)
        self.count += 1

    def walk_local_sources(self):
        labels = queries.labels(self.srcs)
        for src in self.srcs:
            nsrc = os.path.normcase(os.path.abspath(src))
            if any(nsrc == d or nsrc.startswith(d.rstrip(os.sep) + os.sep) for d in self.skipdirs):
                persistence.log("warn", "scan", f"Skipped {src}: it is the backup drive or a folder inside it. Choose a folder outside the backup location.")
            elif not Path(src).is_dir():
                persistence.log("warn", "scan", f"Source not found, keeping its old list: {src}")
                self.keep_src.add(src)
            else:
                self.walk_local(str(Path(src)), labels.get(src) or "root")

    def walk_remote_sources(self):
        for rs in state.SETTINGS.get("remote_sources", []):
            peer = network.PEERS.get(rs.get("pc", ""))
            if peer:
                self.walk_remote(peer, rs["root"])

    def walk_remote(self, peer, root):
        key, label = filesystem.remote_key(peer, root), filesystem.remote_label(root)
        old_key = filesystem.old_remote_key(peer, root)
        rnew, rfailed, refused, moved = {}, [], 0, set()
        where = f"{peer['name']}: {root}"
        jobs.job_progress(self.count, message=f"Scanning {peer['name']} ({root})...", current=where)
        try:
            for item in filesystem.rclient(peer["id"]).walk(root, rules.rules(), self.maxb):
                jobs.check_cancel()
                if item[0] == "!":
                    rfailed.append(os.path.normcase(key + os.sep + item[1].replace("/", os.sep)))
                    continue
                rel_s, size, mtime = item
                if filesystem.clean_remote_rel(rel_s) is None or not isinstance(size, int) or not isinstance(mtime, (int, float)) or size < 0:
                    refused += 1                           # not a file name this PC will ever write to
                    continue
                rel = rel_s.replace("/", os.sep)
                p = key + os.sep + rel
                i = filesystem.fid_of(p)
                if i in rnew:
                    continue
                old = state.INDEX.get(i)
                if old is None:                            # a list written by 1.3.0 or 1.3.1 moves to the new form
                    oid = filesystem.fid_of(old_key + os.sep + rel)
                    old = state.INDEX.get(oid)
                    if old is not None:
                        moved.add(oid)
                rnew[i] = self.record(i, p, key, label, rel, size, mtime, old, remote={"pc": peer["id"], "root": root, "rel": rel_s, "name": peer["name"]})
                self.count += 1
                if self.count % 16 == 0:
                    self.progress(where)
        except remote.RemoteError as e:
            peer_state = network.set_peer_state(peer["id"], network.kind_state(e.kind))
            persistence.log("warn", "scan", f"Could not scan {peer['name']} ({root}): {network.STATE_TEXT[peer_state].rstrip('.')}. Its list is kept from the last scan.")
            self.keep_src.add(key)
            return
        network.set_peer_state(peer["id"], "online")
        state.META.setdefault("remote_scans", {})[f"{peer['id']}/{root}"] = {"at": time.time(), "files": len(rnew), "bytes": sum(f["size"] for f in rnew.values())}
        if refused:
            persistence.log("warn", "scan", f"{peer['name']} ({root}) sent {refused} file names that were refused as unsafe.")
        self.moved |= moved
        self.new.update(rnew)
        self.failed.extend(rfailed)
        self.reached.add(key)

    def merge(self):
        """Swap the new list in, keeping choices made during the scan and the records of anything that could not be read."""
        new = self.new
        with state.LOCK:
            for i, f in state.INDEX.items():
                if i in self.moved:
                    continue
                if i in new:
                    cur = new[i]
                    cur["selected"], cur["reviewed"], cur["backed"] = f["selected"], f.get("reviewed", True), f.get("backed", {})
                elif f["src"] in self.keep_src or any(os.path.normcase(f["path"]).startswith(p + os.sep) for p in self.failed):
                    if f.get("remote") and f["src"] in self.keep_src:
                        f["stale"] = True                  # from the last scan of a PC that cannot be reached now
                    new[i] = f
                elif f.get("backed") and (f["src"] in self.reached or f.get("remote")):
                    state.GONE[i] = f                      # deleted from the PC, but the backup copy stays restorable
            for i in new:
                state.GONE.pop(i, None)
            state.INDEX.clear()
            state.INDEX.update(new)
            persistence.mark()


def scan_job():
    srcs = filesystem.sources()
    if not srcs and not state.SETTINGS.get("remote_sources"):
        raise RuntimeError("No folders are set to be scanned. Turn on 'Scan the whole PC' or add a folder in Settings.")
    run = _Scan(srcs)
    jobs.job_phase("Scanning", total=run.expected, unit="files", message="Scanning...", estimate=True)
    run.walk_local_sources()
    run.walk_remote_sources()
    adopted = adopt_known(run.new)
    run.merge()
    persistence.write_json("gone.json", state.GONE)
    state.META["last_scan"] = time.time()
    state.META["last_scan_count"] = run.count
    persistence.write_json("meta.json", state.META)
    total = sum(f["size"] for f in run.new.values() if not f.get("stale"))
    msg = f"Scanned {run.count:,} files, {formatting.fmt(total)} in total. " + scan_summary()
    if adopted:
        msg += (f" {adopted:,} of the new files are already on the backup drive from another PC: they were added to your backup "
                "list, and the next backup links to those copies without writing them again.")
    persistence.log("info", "scan", msg)
    return msg

def adopt_known(new):
    """New files whose copy another PC already put on the backup drive are added to the backup list, so they are not
    shown as new. Nothing is written here: the next backup confirms the content and links to the copy."""
    if not state.SETTINGS.get("reuse_drive_copies", True):
        return 0
    cats, dests = [], []
    for d in state.SETTINGS["destinations"]:
        if not os.path.isdir(d):
            continue
        dests.append(d)
        try:
            c = filesystem.make_catalog(d)
        except (RuntimeError, OSError):
            continue
        if c.usable:
            cats.append(c)
    if not dests:
        return 0
    jobs.job_phase("Checking the backup drive", message="Looking for copies already on the backup drive...")
    n = 0
    with state.LOCK:
        for i, f in new.items():
            if i in state.INDEX or f.get("stale") or f["selected"] or f.get("reviewed", True) or f["backed"]:
                continue                                   # only files waiting in New files, never one the user decided on
            if at_its_place(dests, f) or any(c.seen(Path(f["rel"]).name, f["size"], f["mtime"]) for c in cats):
                f["selected"], f["reviewed"] = 1, True
                n += 1
    return n

def at_its_place(dests, f):
    """A copy with this file's size and date is already where this PC would put it: backed up earlier (this PC's list was
    lost or reset), or by another PC that backed this PC up over the network. The next backup confirms the content."""
    for d in dests:
        try:
            p, gz = filesystem.find_backup(d, f)
            if p is None:
                continue
            size = drivecopies._gz_size(str(p)) if gz else p.stat().st_size
            if size == (f["size"] & 0xFFFFFFFF if gz else f["size"]) and abs(p.stat().st_mtime - f["mtime"]) <= 2:
                return True
        except (OSError, RuntimeError):
            continue
    return False



