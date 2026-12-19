"""Persistence services for the backup runtime."""
from datetime import datetime
import json
import os
import shutil
import smartsearch
import time
from alaeh_backup import state

def read_json(name, default):
    for n in (name, name + ".bak"):          # a torn or missing file falls back to the last good copy
        try:
            return json.loads((state.DATA / n).read_text("utf8"))
        except (OSError, ValueError):
            continue
    return default

def dumps_stable(obj):
    """JSON of a structure other threads may be changing. Tries without blocking them; after a few collisions it
    serializes under the state lock, so the result is always a consistent snapshot."""
    for _ in range(3):
        try:
            return json.dumps(obj, separators=(",", ":"))
        except RuntimeError:               # "dictionary changed size during iteration"
            time.sleep(0.01)
    with state.LOCK:
        return json.dumps(obj, separators=(",", ":"))

def write_atomic(path, text):
    """Write `text` so that a crash or power cut leaves either the old file or the new one, never a torn file."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)

def write_json(name, obj):
    text = dumps_stable(obj)
    with state.FLUSH_LOCK:
        write_atomic(state.DATA / name, text)

def mark():
    with state.LOCK:
        if not state.SAVE.dirty:
            state.SAVE.first = time.time()
        state.SAVE.dirty = True
        state.SAVE.last = time.time()
        state.VER[0] += 1

def flush():
    """Write the file list to disk. The lock is held only to take a copy, never while writing."""
    with state.LOCK:
        if not state.SAVE.dirty:
            return
        state.SAVE.dirty = False
        items = list(state.INDEX.items())
    try:
        snap = dumps_stable(dict(items))
        with state.FLUSH_LOCK:
            cur = state.DATA / "index.json"
            if cur.exists():                      # keep the last good file; a copy, so index.json is never missing
                shutil.copyfile(cur, state.DATA / "index.json.bak")
            write_atomic(cur, snap)
    except (OSError, ValueError, TypeError):            # disk full or a file held by another program: keep the flag so it is retried
        state.SAVE.dirty = True
        raise

_LAST_SAVE_WARN = [0.0]

def saver():
    while True:
        time.sleep(1)
        now = time.time()
        # wait until changes calm down (a burst of clicks or a running backup is saved once), but never too long
        if state.SAVE.dirty and (now - state.SAVE.last >= 3 or now - state.SAVE.first >= 30):
            try:
                flush()
            except Exception as e:                # the saver must never die: a dead saver means nothing is saved again
                if now - _LAST_SAVE_WARN[0] > 300:
                    _LAST_SAVE_WARN[0] = now
                    try:
                        log("warn", "save", f"Could not save the file list yet, will retry: {e}")
                    except Exception:
                        pass

def memo(key, fn):
    """Cache an answer that only depends on the file list, until the next change to it."""
    with state.LOCK:
        if state._MEMO["ver"] != state.VER[0] or len(state._MEMO["d"]) > 300:
            state._MEMO["ver"], state._MEMO["d"] = state.VER[0], {}
        ver, hit = state.VER[0], state._MEMO["d"].get(key)
    if hit is not None:
        return hit
    val = fn()
    with state.LOCK:
        if state._MEMO["ver"] == ver:
            state._MEMO["d"][key] = val
    return val

def log(level, action, message):
    line = json.dumps({"at": datetime.now().isoformat(sep=" ", timespec="seconds"),
                       "level": level, "action": action, "message": message})
    with state.LOCK:
        f = state.DATA / "logs.jsonl"
        if f.exists() and f.stat().st_size > 5_000_000:
            os.replace(f, state.DATA / "logs.1.jsonl")
        with open(f, "a", encoding="utf8") as fh:
            fh.write(line + "\n")

def read_logs(level="", q="", limit=300):
    out = []
    try:
        lines = (state.DATA / "logs.jsonl").read_text("utf8").splitlines()
    except OSError:
        return out
    sq = smartsearch.Query(q)
    for fuzzy in (False, True):                            # a second pass forgives typos, only if the first found nothing
        if fuzzy and (out or not sq.can_fuzzy):
            break
        for ln in reversed(lines):
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if level and r["level"] != level:
                continue
            if sq.fields.get("level") and r["level"] != sq.fields["level"].replace("warning", "warn"):
                continue
            if sq.fields.get("action") and sq.fields["action"] not in r["action"].lower():
                continue
            if not sq.empty and not sq.match(r["action"] + " " + r["message"], fuzzy=fuzzy):
                continue
            out.append(r)
            if len(out) >= limit:
                break
    return out



