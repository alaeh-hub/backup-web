"""Organize services."""
from . import filesystem
from . import formatting
from . import jobs
from . import persistence
from alaeh_backup import state
from datetime import datetime
from pathlib import Path
import json
import os
import shutil
import string

CATS = {
    "Documents": {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".rtf", ".odt", ".ods", ".csv", ".md", ".epub"},
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".heic", ".tif", ".tiff", ".svg", ".raw", ".cr2", ".nef"},
    "Videos": {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v", ".3gp"},
    "Music": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz", ".iso"},
    "Code": {".py", ".js", ".ts", ".tsx", ".html", ".css", ".json", ".sql", ".php", ".java", ".cs", ".cpp", ".c", ".sh", ".bat"},
}

EXT_CAT = {e: c for c, es in CATS.items() for e in es}

SKIP_DIRS = {"windows", "program files", "program files (x86)", "programdata", "appdata", "$recycle.bin",
             "system volume information", "node_modules", "site-packages", "__pycache__", "recovery", "msocache"}


def drive_roots():
    if os.name == "nt":
        return [f"{c}:\\" for c in string.ascii_uppercase if os.path.exists(f"{c}:\\")]
    return ["/"]

def organize_roots(scope):
    if scope == "pc":
        return drive_roots()
    h = Path.home()
    return [str(h / n) for n in ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music") if (h / n).is_dir()]

def default_org_target():
    best, free = None, -1
    for r in drive_roots():
        u = filesystem.disk(r)
        if u and u["free"] > free:
            best, free = r, u["free"]
    return str(Path(best or Path.home()) / "Ala Eh Organized")

def organize_job(scope, target):
    if scope not in ("personal", "pc"):
        raise RuntimeError("Unknown scope")
    if not target.strip():
        raise RuntimeError("Choose a folder to organize into")
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    tnorm = os.path.normcase(os.path.abspath(target))
    allowed = {e: c for e, c in EXT_CAT.items() if not (scope == "pc" and c == "Code")}
    todo, ignored = [], 0
    mf = state.DATA / "organized-index.json"
    try:
        manifest = json.loads(mf.read_text("utf8"))
    except (OSError, ValueError):
        manifest = {}
    made = {os.path.normcase(os.path.abspath(k)) for k in manifest}
    jobs.job_phase("Looking for files", message="Looking for files to organize...", step=1, steps=2)
    for root in organize_roots(scope):
        rnorm = os.path.normcase(os.path.abspath(root))
        if rnorm == tnorm:
            continue                      # the target is itself a scanned folder: its own output is not new input
        for dp, dirs, names in os.walk(root):
            jobs.check_cancel()
            dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS and not d.startswith(("$", "."))
                       and os.path.normcase(os.path.abspath(os.path.join(dp, d))) != tnorm]
            for n in names:
                c = allowed.get(os.path.splitext(n)[1].lower())
                if not c:
                    ignored += 1
                    continue
                p = os.path.join(dp, n)
                if os.path.normcase(os.path.abspath(p)) in made:
                    continue                  # a file this tool created in an earlier run: output, not input
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                todo.append((p, st.st_size, st.st_mtime, c))
            jobs.job_progress(len(todo), message=f"Found {len(todo):,} files...", current=dp, files_done=len(todo))
    total = sum(t[1] for t in todo)
    u = filesystem.disk(target)
    if u and total > u["free"]:
        raise RuntimeError(f"Not enough space in {target}: needs up to {formatting.fmt(total)}, only {formatting.fmt(u['free'])} free")
    jobs.job_phase("Organizing", total=total, unit="bytes", files_total=len(todo), step=2, steps=2, message=f"Organizing {len(todo)} files ({formatting.fmt(total)})...")
    copied = same = failed = done_b = 0
    try:
        for n, (p, size, mt, c) in enumerate(todo, 1):
            jobs.check_cancel()
            try:
                d = target / c / datetime.fromtimestamp(mt).strftime("%Y")
                base = Path(p)
                dest, k = d / base.name, 2
                skip = False
                while dest.exists():
                    if manifest.get(str(dest)) == p and dest.stat().st_size == size:
                        skip = True
                        break
                    dest = d / f"{base.stem} ({k}){base.suffix}"
                    k += 1
                if skip:
                    same += 1
                else:
                    d.mkdir(parents=True, exist_ok=True)
                    part = dest.with_name(dest.name + ".part")
                    try:
                        shutil.copy2(p, part)
                        os.replace(part, dest)           # a copy is never visible half written
                    finally:
                        part.unlink(missing_ok=True)
                    manifest[str(dest)] = p
                    copied += 1
            except Exception as e:
                failed += 1
                if failed <= 50:
                    persistence.log("error", "organize", f"{p}: {e}")
            done_b += size
            jobs.job_progress(done_b, message=f"{n} of {len(todo)} files", current=p, files_done=n)
    finally:
        persistence.write_atomic(mf, json.dumps(manifest))
        try:
            (target / "organized-index.json").write_text(json.dumps(manifest, indent=1), "utf8")
        except OSError:
            pass
    msg = (f"Organized into {target}: {copied} copied, {same} already there, {failed} failed, "
           f"{ignored} other files ignored (programs, system files)")
    persistence.log("warn" if failed else "info", "organize", msg)
    return msg
