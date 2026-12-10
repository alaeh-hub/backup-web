"""Jobs services."""
from . import persistence
from alaeh_backup import state
from flask import jsonify
import json
import threading
import time
import urllib.request

class Cancelled(Exception):
    pass


def job_set(**kw):
    with state.LOCK:
        state.JOB.update(kw)

def time_left(done, total, elapsed, rate):
    """Seconds left for `total - done`, or None while there is too little to go on. Blends the recent speed with the
    average since the phase began, so one slow or fast moment does not swing the estimate."""
    if total <= 0 or done <= 0 or elapsed < 2:
        return None
    if done >= total:
        return 0
    avg = done / elapsed
    speed = (rate + avg) / 2 if rate > 0 else avg
    return max(1, round((total - done) / speed)) if speed > 0 else None

def job_phase(phase, total=0, unit="files", message=None, files_total=0, estimate=False, step=None, steps=None):
    """Start a new part of the running job: its progress, speed and time left begin again from zero."""
    now = time.time()
    with state.LOCK:
        state.JOB.update(phase=phase, unit=unit, total=total, done=0, files_done=0, files_total=files_total, current="",
                   rate=0.0, eta=None, estimate=estimate)
        if step is not None:
            state.JOB.update(step=step, steps=steps or step)
        if message:
            state.JOB["message"] = message
        state._SPEED.update(t0=now, t=now, done=0, rate=0.0)

def job_progress(done, message=None, current=None, files_done=None, total=None):
    """Report progress in the phase's unit. The speed is sampled at most twice a second and smoothed."""
    now = time.time()
    with state.LOCK:
        if total is not None:
            state.JOB["total"] = total
        dt = now - state._SPEED["t"]
        if dt >= 0.5:
            inst = max(done - state._SPEED["done"], 0) / dt
            state._SPEED["rate"] = inst if state._SPEED["rate"] <= 0 else state._SPEED["rate"] * 0.7 + inst * 0.3
            state._SPEED.update(t=now, done=done)
        state.JOB["done"] = done
        state.JOB["rate"] = round(state._SPEED["rate"], 1)
        state.JOB["eta"] = time_left(done, state.JOB["total"], now - state._SPEED["t0"], state._SPEED["rate"])
        if message is not None:
            state.JOB["message"] = message
        if current is not None:
            state.JOB["current"] = current
        if files_done is not None:
            state.JOB["files_done"] = files_done

def _feed(n):
    fn = getattr(state._FEED, "fn", None)
    if fn:
        fn(n)

def check_cancel():
    if state.CANCEL.is_set():
        raise Cancelled()

def cancel_point():
    """Like check_cancel, for code that can also run outside a job (a stale Cancel flag must not break it)."""
    if state.CANCEL.is_set() and state.JOB["state"] == "running":
        raise Cancelled()

def notify(text):
    url = state.SETTINGS.get("webhook", "")
    if not url:
        return True, ""
    try:
        from .settings import check_webhook
        check_webhook(url)                   # settings.json can be edited by hand: check again before sending
        req = urllib.request.Request(url, data=json.dumps({"text": text, "content": text}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=10).read()
        return True, ""
    except Exception as e:
        persistence.log("warn", "notify", f"Notification failed: {e}")
        return False, str(e)

def start_job(kind, fn, *args):
    with state.LOCK:
        if state.JOB["state"] == "running" or state.INSTALLING.is_set():
            return False
        state.CANCEL.clear()
        state.JOB.update(state="running", type=kind, message="Starting...", done=0, total=0,
                   started=time.time(), finished=None, **state.JOB_IDLE)
        state._SPEED.update(t0=time.time(), t=time.time(), done=0, rate=0.0)

    def run():
        res, job_state = None, "done"
        try:
            res = fn(*args)
        except Cancelled:
            job_state, res = "cancelled", "Cancelled"
            persistence.log("warn", kind, f"{kind.capitalize()} cancelled")
        except Exception as e:
            job_state, res = "error", str(e)
            persistence.log("error", kind, f"{kind.capitalize()} failed: {e}")
            if kind == "backup":
                notify(f"Backup failed: {e}")
        try:
            persistence.flush()
        except OSError as e:
            persistence.log("warn", "save", f"Could not save the file list yet: {e}")
        job_set(state=job_state, message=res or state.JOB["message"], finished=time.time(), eta=None, current="")

    threading.Thread(target=run, daemon=True).start()
    return True

def started(ok):
    return (jsonify(ok=True), 202) if ok else (jsonify(error="Another task is already running"), 409)
