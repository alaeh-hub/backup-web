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

def scan_job():
    match = rules.compile_rules(rules.rules())
    skip_rules = skipped_dirs()
    maxb = int(state.SETTINGS["max_size_mb"]) * 1048576
    skipdirs = {os.path.normcase(os.path.abspath(d)) for d in state.SETTINGS["destinations"]}
    srcs = filesystem.sources()
    if not srcs and not state.SETTINGS.get("remote_sources"):
        raise RuntimeError("No folders are set to be scanned. Turn on 'Scan the whole PC' or add a folder in Settings.")
    lab = queries.labels(srcs)
    auto = state.SETTINGS.get("new_files") == "include"
    expected = int(state.META.get("last_scan_count") or len(state.INDEX) or 0)   # the last scan's size drives the progress estimate
    jobs.job_phase("Scanning", total=expected, unit="files", message="Scanning...", estimate=True)
    new, keep_src, count, failed = {}, set(), 0, []
    tick = [time.monotonic()]

    def scanned(where):
        # By time, not by count: a scan of a few hundred files (a small folder, another PC on the network) must move
        # the bar too. Reporting every 2000 (later 500) files left it at 0% until the scan was over.
        now = time.monotonic()
        if now - tick[0] >= SCAN_TICK:
            tick[0] = now
            jobs.job_progress(count, total=scan_total(expected, count), message=f"Scanned {count:,} files...", current=where, files_done=count)
    sep = os.sep
    for src in srcs:
        root = Path(src)
        nsrc = os.path.normcase(os.path.abspath(src))
        if any(nsrc == d or nsrc.startswith(d.rstrip(os.sep) + os.sep) for d in skipdirs):
            persistence.log("warn", "scan", f"Skipped {src}: it is the backup drive or a folder inside it. Choose a folder outside the backup location.")
            continue                      # the backup drive, or a folder inside it, is never scanned
        if not root.is_dir():
            persistence.log("warn", "scan", f"Source not found, keeping its old list: {src}")
            keep_src.add(src)
            continue
        label = lab.get(src) or "root"
        stack = [(str(root), "")]
        seen = 0
        while stack:
            jobs.check_cancel()
            dp, reld = stack.pop()
            try:
                it = os.scandir(dp)
            except OSError:
                failed.append(os.path.normcase(dp))     # could not be listed: its old records are kept below
                continue
            with it:
                for e in it:
                    seen += 1
                    if seen % 1000 == 0:
                        jobs.check_cancel()                 # one huge flat folder must not outlast Cancel
                    name = e.name
                    rel = reld + sep + name if reld else name
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if getattr(e, "is_junction", lambda: False)() or match(name.lower(), rel.replace(sep, "/").lower()):
                                continue
                            if skipdirs and os.path.normcase(os.path.abspath(e.path)) in skipdirs:
                                continue
                            stack.append((e.path, rel))
                            continue
                        if match(name.lower(), rel.replace(sep, "/").lower()):
                            continue
                        if e.is_symlink():
                            continue                   # a link could pull another file's content into the backup
                        st = e.stat()          # on Windows the size and date come with the folder listing: no extra call
                    except OSError:
                        continue
                    if maxb and st.st_size > maxb:
                        continue
                    p = e.path
                    i = filesystem.fid_of(p)
                    while i in new and new[i]["path"] != p:        # two paths with the same short id
                        i = hashlib.sha1((i + p).encode("utf8", "surrogatepass")).hexdigest()[:12]
                    if i in new:
                        continue                       # the same file under two overlapping folders: the first one wins
                    old = state.INDEX.get(i)
                    keep = bool(old and old.get("backed"))      # its copy is filed under the old label and path: keep them
                    barred = not old and in_skipped(p, skip_rules)     # new inside a folder the user skipped: stays skipped
                    new[i] = {"id": i, "path": p, "src": src, "label": old["label"] if keep else label,
                              "rel": old["rel"] if keep else rel,
                              "size": st.st_size, "mtime": st.st_mtime, "atime": st.st_atime,
                              "selected": old["selected"] if old else int(auto and not barred),
                              "reviewed": old.get("reviewed", True) if old else (auto or barred),
                              "backed": old.get("backed", {}) if old else {}}
                    count += 1
                    if count % 16 == 0:
                        scanned(dp)
    scanned = set(srcs)
    moved_all = set()
    for rs in state.SETTINGS.get("remote_sources", []):          # folders of other paired PCs, read over the network
        peer = network.PEERS.get(rs.get("pc", ""))
        if not peer:
            continue
        rroot = rs["root"]
        key = filesystem.remote_key(peer, rroot)
        rlabel = filesystem.remote_label(rroot)
        rnew, rfailed, refused, moved = {}, [], 0, set()
        old_key = filesystem.old_remote_key(peer, rroot)
        jobs.job_progress(count, message=f"Scanning {peer['name']} ({rroot})...", current=f"{peer['name']}: {rroot}")
        try:
            for item in filesystem.rclient(peer["id"]).walk(rroot, rules.rules(), maxb):
                jobs.check_cancel()
                if item[0] == "!":
                    rfailed.append(os.path.normcase(key + sep + item[1].replace("/", sep)))
                    continue
                rel_s, size, mtime = item
                if filesystem.clean_remote_rel(rel_s) is None or not isinstance(size, int) or not isinstance(mtime, (int, float)) or size < 0:
                    refused += 1                               # not a file name this PC will ever write to
                    continue
                rel = rel_s.replace("/", sep)
                p = key + sep + rel
                i = filesystem.fid_of(p)
                if i in rnew:
                    continue
                old = state.INDEX.get(i)
                if old is None:                                    # a list written by 1.3.0 or 1.3.1 moves to the new form
                    oid = filesystem.fid_of(old_key + sep + rel)
                    old = state.INDEX.get(oid)
                    if old is not None:
                        moved.add(oid)
                keep = bool(old and old.get("backed"))
                barred = not old and in_skipped(p, skip_rules)
                rnew[i] = {"id": i, "path": p, "src": key, "label": old["label"] if keep else rlabel,
                           "rel": old["rel"] if keep else rel, "size": size, "mtime": mtime,
                           "selected": old["selected"] if old else int(auto and not barred),
                           "reviewed": old.get("reviewed", True) if old else (auto or barred),
                           "backed": old.get("backed", {}) if old else {},
                           "remote": {"pc": peer["id"], "root": rroot, "rel": rel_s, "name": peer["name"]}}
                count += 1
                if count % 16 == 0:
                    scanned(f"{peer['name']}: {rroot}")
        except remote.RemoteError as e:
            peer_state = network.set_peer_state(peer["id"], network.kind_state(e.kind))
            why = network.STATE_TEXT[peer_state].rstrip(".")
            persistence.log("warn", "scan", f"Could not scan {peer['name']} ({rroot}): {why}. Its list is kept from the last scan.")
            keep_src.add(key)
            continue
        network.set_peer_state(peer["id"], "online")
        state.META.setdefault("remote_scans", {})[f"{peer['id']}/{rroot}"] = {"at": time.time(), "files": len(rnew), "bytes": sum(f["size"] for f in rnew.values())}
        moved_all.update(moved)
        if refused:
            persistence.log("warn", "scan", f"{peer['name']} ({rroot}) sent {refused} file names that were refused as unsafe.")
        new.update(rnew)
        failed.extend(rfailed)
        scanned.add(key)
    adopted = adopt_known(new)
    with state.LOCK:
        for i, f in state.INDEX.items():
            if i in moved_all:
                continue                                   # carried over to its new form above
            if i in new:                                   # keep any choice made while the scan was running
                cur = new[i]
                cur["selected"], cur["reviewed"], cur["backed"] = f["selected"], f.get("reviewed", True), f.get("backed", {})
            elif f["src"] in keep_src or any(os.path.normcase(f["path"]).startswith(p + os.sep) for p in failed):
                if f.get("remote") and f["src"] in keep_src:
                    f["stale"] = True                      # from the last scan of a PC that cannot be reached now
                new[i] = f                                 # could not be read this time: keep it as it was
            elif f.get("backed") and (f["src"] in scanned or f.get("remote")):
                state.GONE[i] = f                                # deleted from the PC, but the backup copy stays restorable
        for i in new:
            state.GONE.pop(i, None)
        state.INDEX.clear()
        state.INDEX.update(new)
        persistence.mark()
    persistence.write_json("gone.json", state.GONE)
    state.META["last_scan"] = time.time()
    state.META["last_scan_count"] = count
    persistence.write_json("meta.json", state.META)
    total = sum(f["size"] for f in new.values() if not f.get("stale"))     # files of a PC that was not reached are not counted as scanned
    msg = f"Scanned {count:,} files, {formatting.fmt(total)} in total. " + scan_summary()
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



