"""Lifecycle services."""
from alaeh_backup import state
import os
import threading
import time
import updater

def other_windows_open(within=15):
    now = time.time()
    return any(now - t < within for t in list(state.WINDOW_PINGS.values()))

def close_app():
    try:
        if state.EXIT_HOOK:
            state.EXIT_HOOK()
    finally:
        threading.Timer(4, lambda: os._exit(0)).start()      # if the window did not close in time, stop anyway

def update_status(force=False):
    """What the UI shows about updates. GitHub is asked at most once every 6 hours (or when forced)."""
    cur = updater.current_version()
    out = {"enabled": bool(state.SETTINGS.get("update_check", True)), "current": cur, "latest": cur, "available": False,
           "can_install": updater.can_install(), "page": updater.PAGE, "notes": "", "error": ""}
    if not out["enabled"]:
        return out
    with state.UPDATE_LOCK:
        if force or time.time() - state.UPDATE["at"] > 6 * 3600:
            try:
                state.UPDATE["release"], state.UPDATE["error"] = updater.fetch_latest(), ""
            except Exception as e:                  # offline, rate limited, no release yet: never get in the way
                state.UPDATE["release"], state.UPDATE["error"] = None, f"Could not check for updates ({type(e).__name__})."
            state.UPDATE["at"] = time.time() if state.UPDATE["release"] else time.time() - 6 * 3600 + 300     # retry a failure in 5 min
        rel, out["error"] = state.UPDATE["release"], state.UPDATE["error"]
    if rel and rel["version"]:
        out.update(latest=rel["version"], page=rel["page"], notes=rel["notes"],
                   available=updater.parse(rel["version"]) > updater.parse(cur))
    return out
