"""HTTP handlers for settings."""
from flask import Blueprint
from alaeh_backup.services import explain
from alaeh_backup.services import filesystem
from alaeh_backup.services import jobs
from alaeh_backup.services import lifecycle
from alaeh_backup.services import persistence
from alaeh_backup.services import rules
from alaeh_backup.services import settings
from alaeh_backup import state
from flask import jsonify
from flask import request
from pathlib import Path
import os
import string
import threading
import updater

bp = Blueprint('settings', __name__)



@bp.get('/api/settings')
def get_settings():
    return jsonify({**state.SETTINGS, "data_dir": str(state.DATA), "auth_required": bool(state.PASSWORD), "junk_list": rules.JUNK, "rule_presets": rules.RULE_PRESETS, "scan_roots": filesystem.sources(),
                    "pc_name": state.PC["name"],
                    "new_drives": [{"path": d, **c} for d in state.SETTINGS["destinations"] if (c := filesystem.drive_change(d))]})

@bp.post('/api/settings')
def set_settings():
    try:
        s = settings.clean_settings(request.get_json(silent=True) or {})
    except (ValueError, TypeError) as e:
        return jsonify(error=str(e)), 400
    with state.LOCK:
        state.SETTINGS.update(s)
        persistence.mark()                                  # the answers that depend on the settings are rebuilt
    persistence.write_json("settings.json", state.SETTINGS)
    persistence.log("info", "settings", "Settings saved")
    return get_settings()

@bp.post('/api/rules/test')
def rules_test():
    path = str((request.get_json(silent=True) or {}).get("path") or "").strip()
    if not path or len(path) > 1000:
        return jsonify(error="Type or paste the path of a file or folder."), 400
    return jsonify(explain.explain_skip(path))

@bp.post('/api/destinations/use-new')
def use_new_drive_route():
    """Accept the drive that is now on a backup location in place of the one remembered there."""
    d = str((request.get_json(silent=True) or {}).get("path") or "")
    if d not in state.SETTINGS["destinations"]:
        return jsonify(error="That is not one of the backup drives."), 400
    if state.JOB["state"] == "running":
        return jsonify(error="A scan or backup is running. Try again when it has finished."), 409
    if not filesystem.drive_change(d):
        return jsonify(error="Nothing to change: the drive on that location is the one that was used before."), 400
    try:
        n = filesystem.use_new_drive(d)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    return jsonify(path=d, files=n)

@bp.get('/api/pc/preview')
def pc_name_preview():
    """What a name would become on the drive, while it is being typed: the tidied name, the folder, and whether another PC
    already has a folder with that name."""
    try:
        name = filesystem.clean_pc_name(request.args.get("name", ""))
    except ValueError as e:
        return jsonify(ok=False, error=str(e))
    taken = any(filesystem.folder_taken(d, name) for d in state.SETTINGS["destinations"] if os.path.isdir(d))
    return jsonify(ok=True, name=name, folder=filesystem._folder_name(name), taken=taken)

@bp.post('/api/pc/name')
def set_pc_name():
    """Name this PC (the first time) or rename it. The name is what the app and other PCs show, and the folder this PC
    gets on the backup drive follows it."""
    try:
        name = filesystem.clean_pc_name((request.get_json(silent=True) or {}).get("name"))
    except ValueError as e:
        return jsonify(error=str(e)), 400
    old = state.PC["name"]
    with state.LOCK:
        state.PC["name"], state.PC["named"] = name, True
        persistence.mark()
    persistence.write_json("pc.json", state.PC)
    if state.JOB["state"] == "running":
        renamed, pending = [], list(state.SETTINGS["destinations"])          # a backup is writing into the folder: it is renamed at the next one
    else:
        renamed, pending = filesystem.sync_folder_names()
    persistence.log("info", "settings", f"This PC is now called {name}" + (f" (was {old})" if old != name else ""))
    return jsonify(name=name, folder=filesystem._folder_name(name), renamed=renamed, pending=pending)

@bp.get('/api/update')
def update_get():
    return jsonify(lifecycle.update_status(force=request.args.get("force") == "1"))

@bp.post('/api/update/install')
def update_install():
    with state.LOCK:
        if state.JOB["state"] == "running":
            return jsonify(error="A scan, backup or restore is running. Wait for it to finish (or cancel it), then update."), 409
        if state.INSTALLING.is_set():
            return jsonify(error="An update is already being installed."), 409
        state.INSTALLING.set()                       # from here no new scan or backup can start
    st = lifecycle.update_status(force=True)
    if not st["can_install"]:
        state.INSTALLING.clear()
        return jsonify(error="Updating from here only works in the installed Windows app."), 400
    if not st["available"]:
        state.INSTALLING.clear()
        return jsonify(error="You already have the latest version."), 400
    try:
        path = updater.download(state.UPDATE["release"])
    except Exception as e:
        state.INSTALLING.clear()
        persistence.log("error", "update", f"Update to {st['latest']} failed: {e}")
        return jsonify(error=str(e)), 502
    persistence.log("info", "update", f"Updating {st['current']} -> {st['latest']}")
    updater.run_installer(path)
    threading.Timer(1.5, lifecycle.close_app).start()      # the installer helper (started above) finishes the job and reopens the app
    return jsonify(ok=True, version=st["latest"])

@bp.post('/api/webhook/test')
def webhook_test():
    if not state.SETTINGS["webhook"]:
        return jsonify(error="Save a webhook URL first"), 400
    ok, err = jobs.notify("Test message from Ala Eh! File Backup")
    return (jsonify(ok=True) if ok else (jsonify(error=err), 400))

@bp.get('/api/drives')
def drives():
    out = []
    if os.name == "nt":
        for c in string.ascii_uppercase:
            r = f"{c}:\\"
            if os.path.exists(r):
                out.append({"path": r, **(filesystem.disk(r) or {"free": 0, "total": 0})})
    else:
        out = [{"path": "/", **(filesystem.disk("/") or {"free": 0, "total": 0})}, {"path": str(Path.home())}]
    return jsonify(out)

@bp.post('/api/sources/whole-pc')
def whole_pc():
    """Scan every internal drive. A destination folder inside a drive is skipped by the scan itself."""
    src = filesystem.fixed_drives()
    state.SETTINGS["sources"] = src
    persistence.write_json("settings.json", state.SETTINGS)
    persistence.log("info", "settings", f"Scan set to the whole PC: {', '.join(src)}")
    return get_settings()

@bp.get('/api/browse')
def browse():
    if settings.is_unc(request.args.get("path") or ""):
        return jsonify(error="Network paths are not allowed. Use a drive letter."), 400
    p = Path(request.args.get("path") or Path.home())
    if not p.is_dir():
        return jsonify(error=f"Not a folder: {p}"), 400
    dirs = []
    try:
        dirs = sorted((e.name for e in p.iterdir() if e.is_dir()), key=str.lower)[:500]
    except OSError:
        pass
    return jsonify(path=str(p), parent=str(p.parent) if p.parent != p else None, dirs=dirs)



