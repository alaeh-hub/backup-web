"""Mutable application state shared by backup services and API handlers."""
import os
import sys
import threading
from copy import deepcopy
from pathlib import Path

ON_VERCEL = bool(os.environ.get("VERCEL"))
DATA = Path(os.environ.get("BACKUP_DATA_DIR") or (Path("/tmp") / ".ala-eh-backup" if ON_VERCEL else Path.home() / ".ala-eh-backup"))
DATA.mkdir(parents=True, exist_ok=True)


def resolve_dist():
    """Where the built UI lives: unpacked next to the exe in the packaged build, frontend/dist otherwise."""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "frontend_dist"
    return Path(__file__).resolve().parents[2] / "frontend" / "dist"


DIST = resolve_dist()
PASSWORD = os.environ.get("BACKUP_PASSWORD", "")
BIND_HOST = os.environ.get("BACKUP_HOST", "127.0.0.1")
FRONTEND_PORT = int(os.environ.get("FRONTEND_PORT", "5174"))
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}

FLUSH_LOCK = threading.Lock()
LOCK = threading.RLock()
DEFAULTS = {
    "sources": [str(Path.home() / "Documents")],
    "destinations": [str(Path.home() / "Backups")],
    "excludes": [], "whole_pc": True, "skip_junk": True, "new_files": "review",
    "max_size_mb": 0, "versions": 0, "keep_versions": 0,
    "alert_low_space_pct": 10, "alert_stale_days": 7, "compress": False,
    "schedule": {"enabled": False, "time": "22:00", "days": [0, 1, 2, 3, 4, 5, 6]},
    "auto_scan_minutes": 0, "webhook": "", "remote_sources": [],
    "deep_check": False, "update_check": True, "reuse_drive_copies": True,
}
SETTINGS = deepcopy(DEFAULTS)
INDEX = {}
GONE = {}
META = {}
HISTORY = []
VER = [0]


class SaveState:
    """Whether the file list has unsaved changes, and when the changes started and last happened."""
    def __init__(self):
        self.dirty = False
        self.first = 0.0
        self.last = 0.0


SAVE = SaveState()
_MEMO = {"ver": -1, "d": {}}
PC = {"id": "", "name": "", "named": False}      # this PC; changed in place, never rebound
_PCF = {}
_RESOLVED = [0.0]
_TOUCHED = {}
THIS_PC = "this"

JOB_IDLE = {"phase": "", "unit": "", "files_done": 0, "files_total": 0, "current": "", "rate": 0.0, "eta": None,
            "estimate": False, "step": 0, "steps": 0, "summary": None}
JOB = {"state": "idle", "type": "", "message": "", "done": 0, "total": 0, "started": None, "finished": None, **JOB_IDLE}
CANCEL = threading.Event()
INSTALLING = threading.Event()
_SPEED = {"t0": 0.0, "t": 0.0, "done": 0, "rate": 0.0}
_FEED = threading.local()

TOKENS = set()
TOKEN_AGE = {}      # token -> when it was issued
FAILS = {}
WINDOW_PINGS = {}
UPDATE_LOCK = threading.Lock()
UPDATE = {"at": 0.0, "release": None, "error": ""}
EXIT_HOOK = None
