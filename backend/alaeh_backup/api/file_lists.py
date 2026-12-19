"""HTTP handlers for file lists."""
from flask import Blueprint
from alaeh_backup.services import filesystem
from alaeh_backup.services import formatting
from alaeh_backup.services import persistence
from alaeh_backup.services import queries
from alaeh_backup.services import scan
from alaeh_backup import state
from datetime import datetime
from flask import jsonify
from flask import request
import os
import time

bp = Blueprint('file_lists', __name__)



@bp.get('/api/files')
def files():
    a = request.args
    rows = queries.filtered(a)
    now = time.time()
    key = {"size": lambda r: r[0]["size"], "mtime": lambda r: r[0]["mtime"], "score": lambda r: queries.importance(r[0], now)[0],
           "status": lambda r: r[1]}.get(a.get("sort"), lambda r: r[0]["path"].lower())
    rows.sort(key=key, reverse=a.get("dir") == "desc")
    off, lim = max(0, int(a.get("offset", 0))), min(500, max(1, int(a.get("limit", 200))))
    exts = {}
    if off == 0:
        with state.LOCK:
            for f in state.INDEX.values():
                e = os.path.splitext(f["rel"])[1].lower() or "(none)"
                exts[e] = exts.get(e, 0) + 1
    return jsonify(
        total=len(rows), total_bytes=sum(r[0]["size"] for r in rows),
        rows=[{"id": f["id"], "path": f["path"], "size": f["size"], "mtime": f["mtime"],
               "selected": f["selected"], "review": not f.get("reviewed", True), "status": s} for f, s in rows[off:off + lim]],
        exts=sorted(exts.items(), key=lambda x: -x[1])[:40] if off == 0 else [])

@bp.post('/api/files/select')
def select():
    b = request.get_json(silent=True) or {}
    sel = int(bool(b.get("selected")))
    with state.LOCK:
        if "ids" in b:
            targets = [state.INDEX[i] for i in (b["ids"] or []) if i in state.INDEX]
        elif "prefix" in b:
            if not str(b["prefix"]).strip("\\/ "):
                return jsonify(error="No folder given"), 400
            pre = b["prefix"].rstrip("\\/") + os.sep
            targets = [f for f in state.INDEX.values() if f["path"].startswith(pre)]
            scan.set_dir_rule(b["prefix"], not sel)      # skipping a whole folder also covers files added to it later
        elif "dir" in b:
            if not str(b["dir"]).strip():
                return jsonify(error="No folder given"), 400
            d = os.path.normcase(b["dir"])
            targets = [f for f in state.INDEX.values() if os.path.normcase(os.path.dirname(f["path"])) == d]
        elif "filter" in b:
            targets = [f for f, _ in queries.filtered(b.get("filter") or {})]
        else:
            return jsonify(error="Nothing to change"), 400
        for f in targets:
            f["selected"] = sel
            f["reviewed"] = True
        persistence.mark()
    return jsonify(changed=len(targets))

@bp.get('/api/files/<i>/versions')
def versions(i):
    f = state.INDEX.get(i) or state.GONE.get(i)
    if not f:
        return jsonify(error="Unknown file"), 404
    out = []
    for d in state.SETTINGS["destinations"]:
        for e, ts, _ in filesystem.version_files(d, f):
            try:
                out.append({"dest": d, "version": e.name, "size": e.stat().st_size,
                            "at": datetime.strptime(ts, "%Y%m%d-%H%M%S").isoformat(sep=" ")})
            except OSError:
                pass
    return jsonify(out)

@bp.get('/api/explore')
def explore():
    path = (request.args.get("path") or "").strip()
    return jsonify(persistence.memo(("explore", path, tuple(state.SETTINGS["destinations"])), lambda: queries._explore(path)))

@bp.get('/api/review')
def review():
    """New files waiting for a decision."""
    pc, q = request.args.get("pc") or None, (request.args.get("q") or "").strip()
    return jsonify(queries.fresh_pcs(persistence.memo(("review", tuple(filesystem.sources()), pc, q), lambda: queries._collapsed(queries.searched(lambda f: not f.get("reviewed", True), q), pc))))

@bp.get('/api/suggested')
def suggested():
    """New files to start with: recently used, of the kinds people keep, in the places they keep them."""
    return jsonify(persistence.memo(("suggested", tuple(filesystem.sources())), queries._suggested))

@bp.get('/api/quick-picks')
def quick_picks():
    """Shortcuts for the Settings page: places to scan, and the folders and files used most lately (from the last scan)."""
    return jsonify(persistence.memo(("quick", tuple(filesystem.sources())), queries._quick_picks))

@bp.get('/api/selected')
def selected():
    """Files chosen for backup."""
    pc, q = request.args.get("pc") or None, (request.args.get("q") or "").strip()
    return jsonify(queries.fresh_pcs(persistence.memo(("selected", tuple(filesystem.sources()), pc, q), lambda: queries._collapsed(queries.searched(lambda f: bool(f["selected"]), q), pc))))

@bp.get('/api/types')
def types():
    return jsonify(persistence.memo(("types",), queries._types))

@bp.get('/api/biggest')
def biggest():
    return jsonify(persistence.memo(("biggest", tuple(state.SETTINGS["destinations"])), queries._biggest))

@bp.get('/api/presets')
def presets():
    return jsonify([{"key": k, "label": v["label"], "desc": v["desc"]} for k, v in queries.PRESETS.items()])

@bp.post('/api/presets/apply')
def apply_preset():
    """Decide every file still waiting for review (or, with replace_all, every file) using a preset."""
    b = request.get_json(silent=True) or {}
    pr = queries.PRESETS.get(b.get("preset"))
    if not pr:
        return jsonify(error="Unknown preset"), 400
    on = off = on_b = 0
    dry = bool(b.get("dry"))
    with state.LOCK:
        for f in state.INDEX.values():
            if f.get("reviewed", True) and not b.get("replace_all"):
                continue
            want = queries.preset_wants(pr, f)
            if want:
                on, on_b = on + 1, on_b + f["size"]
            else:
                off += 1
            if not dry:
                f["selected"] = int(want)
                f["reviewed"] = True
        if not dry:
            persistence.mark()
    msg = f"{pr['label']}: {on:,} files ({formatting.fmt(on_b)}) will be backed up, {off:,} skipped."
    if not dry:
        persistence.log("info", "preset", msg)
    return jsonify(message=msg, backed=on, skipped=off, bytes=on_b)



