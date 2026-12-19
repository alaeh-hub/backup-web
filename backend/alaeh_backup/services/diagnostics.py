"""A text report for bug reports: versions, counts and recent problems, with paths and secrets removed."""
import os
import platform
import re
import sys
from pathlib import Path

import updater
from alaeh_backup import state
from . import persistence

_HOME = str(Path.home())
_PATH = re.compile(r"[A-Za-z]:\\[^\s\"'<>|]*|\\\\[^\s\"'<>|]+")


def redact(text):
    """Hide the user's name and any path: a path becomes its drive letter and last name only."""
    text = str(text).replace(_HOME, "~")
    return _PATH.sub(lambda m: (m.group(0)[:3] + "...\\" + re.split(r"[\\/]", m.group(0).rstrip("\\/"))[-1]) if len(m.group(0)) > 3 else m.group(0), text)


def build():
    with state.LOCK:
        files = list(state.INDEX.values())
        s = state.SETTINGS
        lines = [
            f"Ala Eh! File Backup {updater.current_version()} ({'installed app' if getattr(sys, 'frozen', False) else 'from source'})",
            f"Windows {platform.version()}" if os.name == "nt" else platform.platform(),
            f"Python {platform.python_version()}",
            f"Files listed: {len(files):,}, chosen: {sum(1 for f in files if f['selected']):,}, waiting for review: {sum(1 for f in files if not f.get('reviewed', True)):,}",
            f"Backup drives: {len(s['destinations'])}, folders scanned: {'whole PC' if s.get('whole_pc') else len(s['sources'])}",
            f"Last backup: {state.META.get('last_backup') or 'never'}",
            "Settings: " + ", ".join(f"{k}={s[k]}" for k in ("skip_junk", "new_files", "versions", "keep_versions", "compress", "deep_check", "update_check", "reuse_drive_copies")),
            f"Webhook: {'set' if s.get('webhook') else 'not set'}",
            f"Password: {'on' if state.PASSWORD else 'off'}",
            "",
            "Recent warnings and errors:",
        ]
    recent = [r for r in persistence.read_logs("", "", 400) if r["level"] in ("warn", "error")][:30]
    lines += [f"{r['at']} {r['level']} {r['action']}: {redact(r['message'])}" for r in recent] or ["none"]
    return "\n".join(lines)
