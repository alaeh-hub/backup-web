"""Preview services."""
from . import network
from alaeh_backup import state
from flask import jsonify
import gzip
import io
import os
from . import filesystem
import re

def preview_source(f):
    """Where to read a file from, best first: the file itself on this PC, a copy on a connected backup drive, or the
    other PC it came from (live). None when it can be read from none of them."""
    if not f.get("remote"):
        try:
            if os.path.isfile(f["path"]):
                return {"kind": "pc", "path": f["path"], "gz": False, "label": "This PC"}
        except OSError:
            pass
    for d in state.SETTINGS["destinations"]:
        if not os.path.isdir(d):
            continue
        try:
            p, gz = filesystem.find_backup(d, f)
        except RuntimeError:
            continue
        if p:
            return {"kind": "drive", "path": str(p), "gz": gz, "dest": d, "label": f"Backup copy on {d}"}
    r = f.get("remote")
    if r and not f.get("stale"):
        peer = network.PEERS.get(r["pc"]) or {}
        return {"kind": "remote", "gz": False, "label": f"Live from {peer.get('name') or r.get('name') or 'the other PC'}"}
    return None

def preview_open(src, f):
    """(a seekable binary file, whether it holds the whole file). A real file is opened as it is; a compressed copy or a
    file on another PC is read into memory, up to PREVIEW_CAP."""
    if src["kind"] != "remote" and not src["gz"]:
        return open(src["path"], "rb"), True
    if src["gz"]:
        with gzip.open(src["path"], "rb") as g:
            data = g.read(PREVIEW_CAP + 1)
    else:
        with filesystem.src_open(f) as r:
            data = r.read(PREVIEW_CAP + 1)
    return io.BytesIO(data[:PREVIEW_CAP]), len(data) <= PREVIEW_CAP

def preview_none(base, reason):
    return jsonify({**base, "mode": "none", "reason": reason})

PREVIEW_CAP = 64 * 1024 * 1024         # the most of one file that is held in memory to look inside it

REMOTE_RAW_CAP = 300 * 1024 * 1024     # the biggest file streamed live from another PC just to be looked at

PART_NAME = re.compile(r"(?:word|ppt|xl)/media/[A-Za-z0-9_ .()\-]{1,120}\.(png|jpe?g|gif|webp|bmp)", re.I)

PART_MAX = 25 * 1024 * 1024

_PART_CACHE = {}                       # the last compressed or remote document opened for its pictures: one entry, so memory stays bounded
