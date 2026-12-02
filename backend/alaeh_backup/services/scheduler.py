"""Scheduler services."""
from . import jobs
from . import persistence
from . import queries
from . import scan
from alaeh_backup import state
from datetime import datetime
from datetime import timedelta
import time

def next_run():
    s = state.SETTINGS["schedule"]
    if not s["enabled"] or not s["days"]:
        return None
    now = datetime.now()
    hh, mm = map(int, s["time"].split(":"))
    for add in range(8):
        d = (now + timedelta(days=add)).replace(hour=hh, minute=mm, second=0, microsecond=0)
        if d.weekday() in s["days"] and (d > now or (add == 0 and state.META.get("last_scheduled") != now.date().isoformat())):
            return d.isoformat(sep=" ", timespec="minutes")
    return None

def scheduled_scan():
    """The scheduled job: scan only. Nothing is copied, so a backup drive on an internal disk never fills up on its own."""
    out = "Scheduled scan: " + scan.scan_job()
    persistence.log("info", "schedule", out)
    jobs.notify(out)
    return out

def scheduler():
    while True:
        time.sleep(20)
        try:
            with state.LOCK:
                busy = state.JOB["state"] == "running"
            if busy:
                continue
            queries.alert_check()
            s, now = state.SETTINGS["schedule"], datetime.now()
            if (s["enabled"] and now.weekday() in s["days"] and now.strftime("%H:%M") >= s["time"]
                    and state.META.get("last_scheduled") != now.date().isoformat()):
                if jobs.start_job("scan", scheduled_scan):
                    state.META["last_scheduled"] = now.date().isoformat()
                    persistence.write_json("meta.json", state.META)
                    persistence.log("info", "schedule", "Scheduled scan started")
                continue
            m = int(state.SETTINGS["auto_scan_minutes"])
            if m and time.time() - max(state.META.get("last_scan", 0), state.META.get("last_scan_try", 0)) >= m * 60:
                state.META["last_scan_try"] = time.time()
                jobs.start_job("scan", scan.scan_job)
        except Exception as e:
            persistence.log("error", "schedule", str(e))
