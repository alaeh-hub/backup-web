"""Restore services for the backup runtime."""
from datetime import datetime
from pathlib import Path
import gzip
import os
import shutil
import time
from . import filesystem
from . import hashing
from . import jobs
from . import persistence
from alaeh_backup import state

def pick_as_of(dest, f, when):
    """The copy of `f` on `dest` that was current at `when` (a datetime): the newest copy whose content is dated on or
    before it. Returns ("current", None) when today's backup already qualifies, ("version", (path, ts, gz)) for an older
    one, or None when nothing on the drive is that old."""
    b = (f.get("backed") or {}).get(dest)
    if b and datetime.fromtimestamp(b["mtime"]) <= when:
        return "current", None
    stamp = when.strftime("%Y%m%d-%H%M%S")
    for e, ts, gz in filesystem.version_files(dest, f):            # newest first
        if ts <= stamp:
            return "version", (e, ts, gz)
    return None

def parse_as_of(raw):
    """'2026-03-01' means the end of that day; '2026-03-01 14:30' that minute."""
    raw = str(raw or "").strip()
    if not raw:
        return None
    for fmt_, end in (("%Y-%m-%d %H:%M", False), ("%Y-%m-%dT%H:%M", False), ("%Y-%m-%d", True)):
        try:
            d = datetime.strptime(raw, fmt_)
            return d.replace(hour=23, minute=59, second=59) if end else d.replace(second=59)
        except ValueError:
            pass
    raise ValueError("Pick a date like 2026-03-01.")

def restore_job(items, target, overwrite, as_of=None):
    filesystem.refresh_destinations(True)
    done = skipped = failed = 0
    jobs.job_phase("Restoring", total=len(items), files_total=len(items), message="Restoring...")
    for n, it in enumerate(items, 1):
        jobs.check_cancel()
        f = None
        try:
            if not isinstance(it, dict):
                raise RuntimeError("bad item")
            f = state.INDEX.get(it.get("id")) or state.GONE.get(it.get("id"))
            d = it.get("dest")
            if not f or d not in state.SETTINGS["destinations"]:
                raise RuntimeError("unknown file or destination")
            ver = str(it.get("version") or "")
            if as_of and not ver:                          # "as it was on that day": today's copy, or the older one that was current then
                pick = pick_as_of(d, f, as_of)
                if pick is None:
                    raise RuntimeError(f"no copy of this file from on or before {as_of:%Y-%m-%d} is kept on the drive")
                if pick[0] == "version":
                    ver = pick[1][0].name
            if ver:
                hit = next(((e, ts, g) for e, ts, g in filesystem.version_files(d, f) if e.name == ver), None)
                if not hit:
                    raise RuntimeError("that older version is no longer on the drive")
                src, gz = hit[0], hit[2]
            else:
                src, gz = filesystem.find_backup(d, f)
            if not src or not src.exists():
                raise RuntimeError("backup copy not found")
            if f.get("remote") and not target:
                raise RuntimeError("Choose a folder to restore into: this file came from another PC.")
            if target:                                     # another PC's files go under that PC's name, so two PCs never mix
                out = Path(target) / (filesystem.folder_of(d, f) if filesystem.foreign_folder(d, f) else "") / f["label"] / f["rel"]
            else:
                out = Path(f["path"])
            if ver:                                        # an older version is put beside the file, never over it
                out = out.with_name(f"{out.stem} (version {hit[1]}){out.suffix}")
            if out.exists() and not overwrite:
                skipped += 1
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            part = out.with_name(out.name + ".restoring")
            try:
                if gz:
                    with gzip.open(src, "rb") as s_, open(part, "wb") as o:
                        shutil.copyfileobj(s_, o, 1 << 20)
                    os.utime(part, (time.time(), f["mtime"]))
                else:
                    shutil.copy2(src, part)
                want = ((f.get("backed") or {}).get(d) or {}).get("hash")
                if want and not ver and not as_of and hashing.hash_file(part, False) != want:
                    raise RuntimeError("the restored file does not match what was backed up (the backup copy may be damaged)")
                os.replace(part, out)
            finally:
                part.unlink(missing_ok=True)
            done += 1
        except Exception as e:
            failed += 1
            persistence.log("error", "restore", f"{f['path'] if f else (it.get('id') if isinstance(it, dict) else it)}: {e}")
        jobs.job_progress(n, message=f"{n} of {len(items)} files", current=f["path"] if f else "", files_done=n)
    msg = f"Restored {done} files to {target or 'their original place'}, {skipped} skipped (already exist), {failed} failed"
    persistence.log("warn" if failed else "info", "restore", msg)
    return msg



