"""HTTP handlers for devices."""
from flask import Blueprint
from alaeh_backup.services import filesystem
from alaeh_backup.services import network
from alaeh_backup.services import persistence
from alaeh_backup.services import queries
from alaeh_backup.services import scheduler
from alaeh_backup import state
from datetime import datetime
from flask import jsonify
from flask import request
from pathlib import Path
import os
import time

bp = Blueprint('devices', __name__)



@bp.get('/api/devices')
def devices():
    """Every PC that has a folder on a backup drive, found by the pc-id.json file each PC leaves there."""
    filesystem.refresh_destinations()
    out = []
    for d in state.SETTINGS["destinations"]:
        entry = {"dest": d, "reachable": os.path.isdir(d), "label": (filesystem.volume_info(d) or ("", ""))[0], "devices": []}
        if entry["reachable"]:
            try:
                kids = list(os.scandir(d))
            except OSError:
                kids = []
            for e in kids:
                try:
                    if e.name.startswith(".") or not e.is_dir(follow_symlinks=False):
                        continue
                    meta = filesystem.read_json_at(Path(e.path) / "pc-id.json")
                    if not isinstance(meta, dict):
                        continue
                    ch = Path(e.path) / "choices.json.gz"
                    last = datetime.fromtimestamp(ch.stat().st_mtime).isoformat(sep=" ", timespec="seconds") if ch.exists() else None
                    other = str(meta.get("last_backup") or "").replace("T", " ") or None       # set when another PC backed this one up
                    by = [str(x) for x in meta.get("backed_up_by", []) if isinstance(x, str)] if isinstance(meta.get("backed_up_by"), list) else []
                    entry["devices"].append({"folder": e.name, "name": str(meta.get("name") or e.name), "user": str(meta.get("user") or ""),
                                             "first_backup": meta.get("first_backup"), "last_backup": max(filter(None, (last, other)), default=None),
                                             "backed_up_by": by, "this_pc": meta.get("id") == state.PC["id"]})
                except OSError:
                    continue
            entry["devices"].sort(key=lambda x: (not x["this_pc"], x["name"].lower()))
        out.append(entry)
    return jsonify(out)

@bp.get('/api/devices/size')
def device_size():
    """Size of one PC's folder on a backup drive. Walking a big drive takes a while, so it runs when asked and stops after 60 s."""
    d, folder = request.args.get("dest", ""), request.args.get("folder", "")
    if d not in state.SETTINGS["destinations"] or not folder or folder != os.path.basename(folder) or folder.startswith("."):
        return jsonify(error="Unknown backup folder"), 400
    root = Path(d) / folder
    total = files = 0
    stack, t0, complete = [str(root)], time.time(), True
    while stack:
        if time.time() - t0 > 60:
            complete = False
            break
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            total += e.stat(follow_symlinks=False).st_size
                            files += 1
                    except OSError:
                        pass
        except OSError:
            pass
    return jsonify(bytes=total, files=files, complete=complete)

@bp.get('/api/folders')
def folders():
    agg = {}
    with state.LOCK:
        for f in state.INDEX.values():
            parts = Path(f["rel"]).parts
            if len(parts) < 2:
                continue
            prefix = os.path.join(f["src"], parts[0])
            a = agg.setdefault(prefix, {"prefix": prefix, "name": f"{f['label']}/{parts[0]}",
                                        "files": 0, "bytes": 0, "selected": 0})
            a["files"] += 1
            a["bytes"] += f["size"]
            a["selected"] += f["selected"]
    return jsonify(sorted(agg.values(), key=lambda x: -x["bytes"])[:200])

@bp.get('/api/stats')
def stats():
    filesystem.refresh_destinations()
    ds = state.SETTINGS["destinations"]
    r = dict(persistence.memo(("stats", tuple(ds)), queries._stats_core))
    r["destinations"] = [{"path": d, "pc_folder": filesystem.pc_folder(d), "label": (filesystem.volume_info(d) or ("", ""))[0],
                          "new_drive": filesystem.drive_change(d), **(filesystem.disk(d) or {"free": None, "total": None})} for d in ds]
    r["last_backup"] = state.META.get("last_backup")
    r["next_run"] = scheduler.next_run()
    r["alerts"] = queries.compute_alerts(r)
    r["last_verify"] = state.META.get("last_verify")
    r["sharing"] = bool(network.AGENT.server)
    r["sharing_connected"] = len(network.AGENT.status()["connected"]) if network.AGENT.server else 0
    return jsonify(r)



