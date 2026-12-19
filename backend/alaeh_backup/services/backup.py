"""Backup services for the backup runtime."""
from datetime import datetime
from pathlib import Path
import gzip
import hashlib
import json
import os
import remote
import shutil
import time
from . import filesystem
from . import formatting
from . import hashing
from . import jobs
from . import network
from . import persistence
from . import queries
from . import scan
from alaeh_backup import state

def copy_hashed(f, part, gz):
    """Copy the source to `part` and return the SHA-256 of the bytes actually copied. A file that changed while it was
    read is refused, so a half-edited copy is never recorded as backed up."""
    before = filesystem.src_stat(f)
    sha = hashlib.sha256()
    with filesystem.src_open(f) as s, (gzip.open(part, "wb", compresslevel=6) if gz else open(part, "wb")) as o:
        for chunk in iter(lambda: s.read(1 << 20), b""):
            jobs.cancel_point()
            sha.update(chunk)
            o.write(chunk)
            jobs._feed(len(chunk))
        o.flush()
        if not gz:
            os.fsync(o.fileno())             # on disk before it replaces the old copy: a power cut must not leave an empty "backup"
    after = filesystem.src_stat(f)
    if (after.st_size, after.st_mtime) != (before.st_size, before.st_mtime) or (before.st_size, before.st_mtime) != (f["size"], f["mtime"]):
        raise RuntimeError("the file changed while it was being backed up; it will be tried again on the next backup")
    if gz or f.get("remote"):
        os.utime(part, (time.time(), f["mtime"]))
    else:
        shutil.copystat(f["path"], part)
    return sha.hexdigest()

def copy_to(dest, f, h):
    gz = state.SETTINGS["compress"]
    tgt = filesystem.target_of(dest, f, gz, create=True)
    filesystem.stamp_folder(dest, f)
    tgt.parent.mkdir(parents=True, exist_ok=True)
    keep = max(0, int(state.SETTINGS.get("keep_versions") or 0))
    if tgt.exists() and not f["backed"].get(dest):
        keep = max(keep, 1)                   # a copy this PC did not write (another PC's, or a file of the same name): never lose it
    if tgt.exists() and keep > 0:
        filesystem.archive_version(dest, f, tgt, keep)
    part = tgt.with_name(tgt.name + ".part")
    try:
        h = copy_hashed(f, part, gz)          # the hash of what was really written, not of an earlier read
        os.replace(part, tgt)
    finally:
        part.unlink(missing_ok=True)
    other = filesystem.target_of(dest, f, not gz)
    if other.exists():
        if keep > 0:
            filesystem.archive_version(dest, f, other, keep)
        else:
            other.unlink(missing_ok=True)
    record(f, dest, h)

def reuse_copy(dest, f, h, cat):
    """Another PC already stored this exact content on `dest`: link to it instead of writing it again.
    The link is a second name for the same data (NTFS), so it costs no space and the original is never touched.
    Returns False (and changes nothing) when there is no such copy, or the drive cannot link."""
    gz = state.SETTINGS["compress"]
    src = cat.find(h, f["size"], Path(f["rel"]).name, gz)
    tgt = filesystem.target_of(dest, f, gz, create=True)
    if not src or os.path.normcase(src) == os.path.normcase(str(tgt)):
        return False
    filesystem.stamp_folder(dest, f)
    tgt.parent.mkdir(parents=True, exist_ok=True)
    tmp = tgt.with_name(tgt.name + ".part")
    try:
        tmp.unlink(missing_ok=True)
        os.link(src, tmp)                          # nothing is changed yet if the drive cannot link (FAT, exFAT, network)
    except OSError:
        return False
    try:
        st = filesystem.src_stat(f)
        if (st.st_size, st.st_mtime) != (f["size"], f["mtime"]):
            raise RuntimeError("the file changed while it was being backed up; it will be tried again on the next backup")
        keep = max(0, int(state.SETTINGS.get("keep_versions") or 0))
        if tgt.exists() and not f["backed"].get(dest):
            keep = max(keep, 1)
        if tgt.exists() and keep > 0:
            filesystem.archive_version(dest, f, tgt, keep)
        os.replace(tmp, tgt)
    finally:
        tmp.unlink(missing_ok=True)
    other = filesystem.target_of(dest, f, not gz)
    if other.exists():
        if int(state.SETTINGS.get("keep_versions") or 0) > 0:
            filesystem.archive_version(dest, f, other, int(state.SETTINGS["keep_versions"]))
        else:
            other.unlink(missing_ok=True)
    record(f, dest, h)
    return True

def migrate_legacy_remote(ds):
    """Move what versions 1.3 to 1.5 stored under this PC's folder (Remote PCs / name (id) / folder) into the folder of
    the PC it came from. The copies are renamed, never rewritten, and a file is only switched over when every copy
    of it moved; otherwise it stays where it was and keeps working."""
    with state.LOCK:
        items = [f for f in list(state.INDEX.values()) + list(state.GONE.values()) if filesystem.is_legacy_remote(f)]
    n = 0
    for f in items:
        jobs.check_cancel()
        nf = {**f, "label": filesystem.remote_label(f["remote"]["root"])}
        done, ok, empty = [], True, []
        try:
            for d in ds:
                pairs = []
                for gz in (False, True):
                    old = filesystem.target_of(d, f, gz)
                    if old.exists():
                        pairs.append((old, filesystem.target_of(d, nf, gz, create=True)))
                for e, _, _ in filesystem.version_files(d, f):
                    pairs.append((e, filesystem.vdir(d, nf) / e.name))
                for old, new in pairs:
                    if new.exists():
                        ok = False                      # something is already there: leave the old copy alone
                        break
                    new.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(old, new)
                    done.append((old, new))
                    empty.append((d, old.parent))
                if pairs and ok:
                    filesystem.stamp_folder(d, nf)
                if not ok:
                    break
        except (OSError, RuntimeError) as e:
            ok = False
            persistence.log("warn", "backup", f"Could not move {f['path']} into its own PC folder: {e}")
        if ok:
            for d, p in empty:                          # the legacy folders that are now empty go away
                stop = Path(d) / ".versions" if ".versions" in p.parts else Path(d) / filesystem.pc_folder(d)
                while stop in p.parents and p.is_dir() and not any(p.iterdir()):
                    p.rmdir()
                    p = p.parent
            with state.LOCK:
                f["label"] = nf["label"]
            n += 1
        else:
            for old, new in reversed(done):             # put back what moved, so the file is found in one place only
                try:
                    os.replace(new, old)
                except OSError:
                    pass
    if n:
        with state.LOCK:
            persistence.mark()
        persistence.write_json("gone.json", state.GONE)
        persistence.log("info", "backup", f"Moved {n:,} files of other PCs into those PCs' own folders on the backup drive.")
    return n

def record(f, dest, h):
    with state.LOCK:
        f["backed"][dest] = {"hash": h, "size": f["size"], "mtime": f["mtime"],
                             "at": datetime.now().isoformat(sep=" ", timespec="seconds")}
        persistence.mark()

def deep_changed(ds, already):
    """Chosen files that look unchanged (same size and date) but whose content no longer matches what was backed up."""
    with state.LOCK:
        cand = [f for f in state.INDEX.values() if f["selected"] and f["id"] not in already and queries.status(f, ds) == "backed_up"]
    jobs.job_phase("Comparing contents", total=len(cand), files_total=len(cand), message="Comparing file contents...")
    out = []
    for n, f in enumerate(cand, 1):
        jobs.check_cancel()
        try:
            h = filesystem.src_hash(f)
        except (OSError, remote.RemoteError, RuntimeError):
            continue
        if any(f["backed"][d].get("hash") != h for d in ds):
            out.append(f)
        jobs.job_progress(n, message=f"Comparing contents: {n} of {len(cand)} files", current=f["path"], files_done=n)
    return out

def check_destinations(ds):
    """Refuse to start when a drive is missing, swapped or unusable; create the folders this PC needs."""
    for d in ds:
        saved, info = state.SETTINGS.get("dest_vols", {}).get(d), filesystem.volume_info(d)
        if saved and info and info[1] != saved:
            raise RuntimeError(f"A different drive is on {d} than the one used before. If it is your new backup drive, "
                               "open Settings > Backup drives and choose Use this drive.")
        if saved and not info:
            raise RuntimeError(f"The backup drive is not connected: {d} is missing or is a different drive.")
    for d in ds:
        try:
            os.makedirs(d, exist_ok=True)
        except OSError as e:
            raise RuntimeError(f"Cannot use destination {d}: {e}")
        filesystem.pc_folder(d, create=True)

def drop_unreachable(todo):
    """Ask the other PCs behind remote files whether they are still there; drop (and mark stale) the files of those that are not."""
    waiting = sorted({f["remote"]["pc"] for f in todo if f.get("remote")})
    if not waiting:
        return todo
    network.probe_peers(set(waiting))
    gone_pcs = {pid for pid in waiting if network.PEER_STATE.get(pid, {}).get("state") != "online"}
    for pid in gone_pcs:
        peer = network.PEERS.get(pid)
        persistence.log("warn", "backup", f"Skipped the files of {peer['name'] if peer else 'a PC'}: {network.PEER_STATE[pid]['text'].rstrip('.')}.")
    keep = []
    for f in todo:
        if f.get("remote") and f["remote"]["pc"] in gone_pcs:
            f["stale"] = True
        else:
            keep.append(f)
    return keep

def check_space(todo, ds):
    """Raise when a drive cannot hold what is about to be copied (a changed file replaces its old copy)."""
    need = {d: 0 for d in ds}
    for f in todo:
        for d in ds:
            b = f["backed"].get(d)
            if b and b["size"] == f["size"] and b["mtime"] == f["mtime"]:
                continue
            try:
                p, _ = filesystem.find_backup(d, f)
                have = p.stat().st_size if p else 0
            except OSError:
                have = 0
            need[d] += max(f["size"] - have, 0)
    for d in ds:
        u = filesystem.disk(d)
        if u and need[d] > u["free"]:
            raise RuntimeError(f"Not enough space on {d}: needs {formatting.fmt(need[d])}, only {formatting.fmt(u['free'])} free")

class Tally:
    """What a backup run did, file by file."""
    def __init__(self):
        self.copied = self.skipped = self.failed = self.bytes = self.reused = self.reused_bytes = self.present = 0
        self.errors = []

def copy_file(f, ds, cats, tally):
    """Bring one file up to date on every drive and count the outcome."""
    st = filesystem.src_stat(f)
    with state.LOCK:
        f["size"], f["mtime"] = st.st_size, st.st_mtime
        persistence.mark()
    h = filesystem.src_hash(f)
    did = bad = linked = False
    for d in ds:
        b = f["backed"].get(d)
        if b and b["hash"] == h:
            record(f, d, h)                                    # content unchanged, only the timestamp moved
            continue
        try:
            if filesystem.already_stored(d, f, h):
                filesystem.stamp_folder(d, f)
                record(f, d, h)
                linked = True
                tally.present += 1
            elif state.SETTINGS.get("reuse_drive_copies", True) and cats[d].usable and reuse_copy(d, f, h, cats[d]):
                linked = True
                tally.reused += 1
                tally.reused_bytes += f["size"]
            else:
                copy_to(d, f, h)
                did = True
                tally.bytes += f["size"]
        except jobs.Cancelled:
            raise
        except Exception as e:
            bad = True
            tally.errors.append(f"{f['path']} -> {d}: {e}")
    if bad:
        tally.failed += 1
    elif did:
        tally.copied += 1
    elif not linked:
        tally.skipped += 1

def copy_all(todo, ds):
    """Copy every pending file, reporting progress by bytes."""
    tally, done_b = Tally(), 0
    cats = {d: filesystem.make_catalog(d) for d in ds}         # copies other PCs already put on the drive
    for n, f in enumerate(todo, 1):
        jobs.check_cancel()
        jobs.job_progress(done_b, current=f["path"])
        span, seen, base, size = max(f["size"] * (1 + len(ds)), 1), [0], done_b, f["size"]       # a file is read once to hash it, once per drive
        state._FEED.fn = lambda k, span=span, seen=seen, base=base, size=size: (
            seen.__setitem__(0, seen[0] + k), jobs.job_progress(base + min(size, size * seen[0] // span)))
        try:
            copy_file(f, ds, cats, tally)
        except jobs.Cancelled:
            raise
        except Exception as e:
            tally.failed += 1
            tally.errors.append(f"{f['path']}: {e}")
        finally:
            state._FEED.fn = None
        done_b += size
        jobs.job_progress(done_b, message=f"{n} of {len(todo)} files", files_done=n)
    return tally

def touch_pc_folders():
    """Stamp each other PC's folder with when it was last backed up from here."""
    for d, folder in list(state._TOUCHED):
        idf = Path(d) / folder / "pc-id.json"
        data = filesystem.read_json_at(idf)
        if isinstance(data, dict):
            data["last_backup"] = datetime.now().isoformat(sep=" ", timespec="seconds")
            try:
                filesystem.write_json_at(idf, data)
            except OSError:
                pass

def finish_backup(tally, secs, trigger, ds, unreachable):
    """Log, remember and announce the result of a backup run."""
    for e in tally.errors[:50]:
        persistence.log("error", "backup", e)
    jobs.job_set(summary={"copied": tally.copied, "failed": tally.failed, "unchanged": tally.skipped + tally.present + tally.reused,
                          "bytes": tally.bytes, "seconds": secs})
    touch_pc_folders()
    msg = (f"Backup ({trigger}): {tally.copied} copied ({formatting.fmt(tally.bytes)}), {tally.skipped} unchanged, "
           + (f"{tally.present} already on the drive at their place (backed up earlier, by this PC or another), " if tally.present else "")
           + (f"{tally.reused} already on the drive from another PC and reused ({formatting.fmt(tally.reused_bytes)} not written again), " if tally.reused else "")
           + f"{tally.failed} failed in {secs}s" + (f". {unreachable:,} files on a PC that cannot be reached were skipped." if unreachable else ""))
    persistence.log("warn" if tally.failed else "info", "backup", msg)
    now = datetime.now().isoformat(sep=" ", timespec="seconds")
    with state.LOCK:
        state.HISTORY.append({"at": now, "trigger": trigger, "copied": tally.copied, "skipped": tally.skipped, "failed": tally.failed,
                              "copied_bytes": tally.bytes, "seconds": secs})
        del state.HISTORY[:-500]
        state.META["last_backup"] = now
    persistence.write_json("history.json", state.HISTORY)
    persistence.write_json("meta.json", state.META)
    save_state_copy(ds)
    jobs.notify(msg)
    return msg

def backup_job(trigger="manual", scan_first=False):
    state._PCF.clear()                       # re-check which folder on the drive belongs to this PC
    state._TOUCHED.clear()
    filesystem.refresh_destinations(True)
    filesystem.sync_folder_names()
    if scan_first:
        jobs.job_set(step=1, steps=2)
        scan.scan_job()
        jobs.job_phase("Getting ready", message="Getting the backup ready...", step=2, steps=2)
    ds = list(state.SETTINGS["destinations"])
    if not ds:
        raise RuntimeError("No backup destination is set. Add one in Settings.")
    check_destinations(ds)
    migrate_legacy_remote(ds)
    with state.LOCK:
        todo = [f for f in state.INDEX.values() if queries.is_pending(f, ds)]
    todo = drop_unreachable(todo)
    if state.SETTINGS.get("deep_check"):
        todo += deep_changed(ds, {f["id"] for f in todo})
    now = time.time()
    todo.sort(key=lambda f: -queries.importance(f, now)[0])        # the files that matter most go first
    unreachable = sum(1 for f in state.INDEX.values() if f.get("stale") and f["selected"] and queries.status(f, ds) != "backed_up")
    if not todo:
        msg = ("Everything is already backed up. Nothing new or changed to copy." if not unreachable
               else f"Nothing could be copied: {unreachable:,} chosen files are on a PC that cannot be reached right now.")
        persistence.log("info", "backup", msg)
        jobs.job_set(summary={"copied": 0, "failed": 0, "unchanged": 0, "bytes": 0, "seconds": 0})
        return msg
    check_space(todo, ds)
    total_b = sum(f["size"] for f in todo)
    jobs.job_phase("Copying", total=total_b, unit="bytes", files_total=len(todo), message=f"Backing up {len(todo)} files ({formatting.fmt(total_b)})...")
    t0 = time.time()
    tally = copy_all(todo, ds)
    return finish_backup(tally, round(time.time() - t0, 1), trigger, ds, unreachable)

def save_state_copy(ds):
    """Keep this PC's skip/backup choices on the backup drive too, so a reinstalled PC does not lose them."""
    with state.LOCK:
        snap = {i: [f["path"], f["selected"], int(f.get("reviewed", True))] for i, f in state.INDEX.items()}
    for d in ds:
        try:
            with gzip.open(Path(d) / filesystem.pc_folder(d) / "choices.json.gz", "wt", encoding="utf8") as o:
                json.dump({"pc": state.PC["name"], "saved": datetime.now().isoformat(timespec="seconds"),
                           "files": snap, "excludes": state.SETTINGS["excludes"],
                           "skipped_dirs": state.META.get("skipped_dirs", [])}, o, separators=(",", ":"))
        except OSError as e:
            persistence.log("warn", "backup", f"Could not save choices on {d}: {e}")

def verify_job():
    filesystem.refresh_destinations(True)
    ds = []
    for d in list(state.SETTINGS["destinations"]):          # an unplugged or swapped drive is not "missing copies": leave its records alone
        saved, info = state.SETTINGS.get("dest_vols", {}).get(d), filesystem.volume_info(d)
        if (saved and info and info[1] != saved) or (saved and not info) or not os.path.isdir(d):
            persistence.log("warn", "verify", f"Skipped {d}: the backup drive is not connected (or is a different drive).")
            continue
        ds.append(d)
    if not ds:
        raise RuntimeError("No backup drive is connected, so nothing could be verified.")
    with state.LOCK:
        items = [(f, d) for f in state.INDEX.values() for d in ds if d in f["backed"]]
    jobs.job_phase("Checking copies", total=len(items), files_total=len(items), message="Verifying backups...")
    ok = bad = 0
    for n, (f, d) in enumerate(items, 1):
        jobs.check_cancel()
        p, gz = filesystem.find_backup(d, f)
        problem = None
        if p is None:
            problem = "copy is missing"
        else:
            try:
                if hashing.hash_file(p, gz, cancellable=True) != f["backed"][d]["hash"]:
                    problem = "copy is corrupt (hash mismatch)"
            except jobs.Cancelled:
                raise
            except Exception as e:
                problem = f"cannot read copy: {e}"
        if problem:
            bad += 1
            persistence.log("error", "verify", f"{f['path']} on {d}: {problem}. It will be backed up again.")
            with state.LOCK:
                f["backed"].pop(d, None)
                persistence.mark()
        else:
            ok += 1
        jobs.job_progress(n, message=f"{n} of {len(items)} copies checked", current=f["path"], files_done=n)
    msg = f"Verified {ok} copies OK, {bad} problems"
    persistence.log("warn" if bad else "info", "verify", msg)
    state.META["last_verify"] = {"at": datetime.now().isoformat(sep=" ", timespec="seconds"), "ok": ok, "bad": bad}
    persistence.write_json("meta.json", state.META)
    if bad:
        jobs.notify(msg)
    return msg



