"""HTTP handlers for preview."""
from flask import Blueprint
from alaeh_backup.services import filesystem
from alaeh_backup.services import formatting
from alaeh_backup.services import network
from alaeh_backup.services import preview_service
from alaeh_backup.services import queries
from alaeh_backup import state
from flask import Response
from flask import jsonify
from flask import request
from flask import send_file
import gzip
import io
import os
import preview as preview_lib
import remote

bp = Blueprint('preview', __name__)



@bp.get('/api/preview/<i>')
def preview_info(i):
    """What the Preview window shows for one file: how to show it, and the content for the kinds that are read here."""
    f = state.INDEX.get(i) or state.GONE.get(i)
    if not f:
        return jsonify(error="Unknown file"), 404
    ds = state.SETTINGS["destinations"]
    name = os.path.basename(f["path"])
    base = {"id": i, "name": name, "path": f["path"], "size": f["size"], "mtime": f["mtime"], "gone": i in state.GONE and i not in state.INDEX,
            "status": queries.status(f, ds), "selected": int(f.get("selected") or 0), "reviewed": bool(f.get("reviewed", True)), "backed": [{"dest": d, "at": b.get("at", "")} for d, b in (f.get("backed") or {}).items()],
            "from_pc": (network.PEERS.get(f["remote"]["pc"]) or {}).get("name") or f["remote"].get("name") if f.get("remote") else None}
    src = preview_service.preview_source(f)
    if not src:
        why = ("That PC cannot be reached right now, and no connected backup drive has a copy." if f.get("remote")
               else "The file is no longer on this PC, and no connected backup drive has a copy. Connect the backup drive to look at it.")
        return preview_service.preview_none(base, why)
    base["source"] = src["label"]
    mode = preview_lib.mode_for(name)
    try:
        if src["kind"] == "remote" and f["size"] > preview_service.REMOTE_RAW_CAP:
            return preview_service.preview_none(base, "This file is large and is on another PC. Back it up first, then it can be previewed from the drive.")
        if preview_lib.raw_mode(name):
            extra = {}
            if mode == "audio" and preview_lib.ext_of(name) == "mp3" and src["kind"] != "remote":
                try:
                    with (gzip.open(src["path"], "rb") if src["gz"] else open(src["path"], "rb")) as fh:
                        extra["tags"] = preview_lib.id3_tags(fh.read(1_000_000))
                except (OSError, EOFError):
                    pass
            return jsonify({**base, "mode": mode, "raw": f"/api/preview/{i}/raw", **extra})
        fh, whole = preview_service.preview_open(src, f)
        with fh:
            try:
                out = preview_lib.build(name, fh, f["size"])
            except (preview_lib.zipfile.BadZipFile, preview_lib.tarfile.TarError, preview_lib.ET.ParseError, EOFError, ValueError, KeyError, OSError) as e:
                fh.seek(0)
                out = {**preview_lib.hex_preview(fh), "note": f"This looks like a {mode} file but it could not be read as one ({e.__class__.__name__}), so the start of its bytes is shown instead."}
            if not whole and out.get("mode") != "text":
                out["note"] = f"This file is bigger than {formatting.fmt(preview_service.PREVIEW_CAP)}, so only its start could be read."
    except remote.RemoteError as e:
        return preview_service.preview_none(base, f"Could not read it from the other PC: {e}")
    except OSError as e:
        return preview_service.preview_none(base, f"Could not read the file: {e}")
    return jsonify({**base, **out})

@bp.get('/api/preview/<i>/part')
def preview_part(i):
    """One picture from inside a Word, PowerPoint or Excel file, for the preview to draw in the page. Only pictures under the
    document's media folder, only picture types, size-limited, and served in a sandbox."""
    f = state.INDEX.get(i) or state.GONE.get(i)
    if not f:
        return jsonify(error="Unknown file"), 404
    name = request.args.get("name", "")
    m = preview_service.PART_NAME.fullmatch(name)
    if not m or ".." in name or preview_lib.ext_of(f["path"]) not in ("docx", "docm", "pptx", "pptm", "xlsx", "xlsm"):
        return jsonify(error="Not a picture inside this file"), 400
    src = preview_service.preview_source(f)
    if not src:
        return jsonify(error="No copy of this file can be read right now"), 404
    try:
        if src["kind"] != "remote" and not src["gz"]:
            zf = preview_lib.zipfile.ZipFile(src["path"])
        else:
            key = (i, f["size"], f["mtime"], src["kind"])
            if preview_service._PART_CACHE.get("key") != key:
                fh, whole = preview_service.preview_open(src, f)
                preview_service._PART_CACHE.clear()
                preview_service._PART_CACHE.update(key=key, data=fh.getvalue() if whole else b"")
            zf = preview_lib.zipfile.ZipFile(io.BytesIO(preview_service._PART_CACHE["data"]))
        with zf:
            info = zf.getinfo(name)
            if info.file_size > preview_service.PART_MAX:
                return jsonify(error="That picture is too large to show"), 413
            data = zf.read(info)
    except KeyError:
        return jsonify(error="No such picture in this file"), 404
    except (OSError, preview_lib.zipfile.BadZipFile, remote.RemoteError) as e:
        return jsonify(error=f"Could not read it: {e}"), 404
    mime = {"png": "image/png", "gif": "image/gif", "webp": "image/webp", "bmp": "image/bmp"}.get(m.group(1).lower(), "image/jpeg")
    resp = Response(data, mimetype=mime)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Content-Security-Policy"] = "sandbox; default-src 'none'; img-src 'self' data:"
    resp.headers["Cache-Control"] = "private, max-age=300"
    return resp

@bp.get('/api/preview/<i>/raw')
def preview_raw(i):
    """The file's own bytes, for the browser to show (images, PDF, video, audio only). Never an HTML or script type, and
    everything but a PDF is served in a sandbox, so even an SVG with a script in it cannot run."""
    f = state.INDEX.get(i) or state.GONE.get(i)
    if not f:
        return jsonify(error="Unknown file"), 404
    mime = preview_lib.raw_type(f["path"])
    if not mime:
        return jsonify(error="This kind of file cannot be shown directly"), 415
    src = preview_service.preview_source(f)
    if not src:
        return jsonify(error="No copy of this file can be read right now"), 404
    if src["kind"] == "remote" and f["size"] > preview_service.REMOTE_RAW_CAP:
        return jsonify(error="Too large to show live from another PC"), 413
    try:
        if src["kind"] != "remote" and not src["gz"]:
            resp = send_file(src["path"], mimetype=mime, conditional=True, max_age=0)
        else:
            def chunks():
                try:
                    with (gzip.open(src["path"], "rb") if src["gz"] else filesystem.src_open(f)) as fh:
                        for c in iter(lambda: fh.read(1 << 20), b""):
                            yield c
                except (OSError, remote.RemoteError):
                    return
            resp = Response(chunks(), mimetype=mime)
    except OSError as e:
        return jsonify(error=str(e)), 404
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "private, no-cache"
    if mime != "application/pdf":
        resp.headers["Content-Security-Policy"] = "sandbox; default-src 'none'; img-src 'self' data:; media-src 'self'; style-src 'unsafe-inline'"
    return resp



