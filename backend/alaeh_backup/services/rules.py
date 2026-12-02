"""Rules services."""
from alaeh_backup import state
import fnmatch
import os
import re

def excluded(name, rel, pats):
    rel = rel.replace(os.sep, "/").lower()
    name = name.lower()
    for p in pats:
        p = p.lower()
        if p.startswith("/"):
            a = p[1:]
            if rel == a or rel.startswith(a + "/"):
                return True
        elif fnmatch.fnmatchcase(name, p) or fnmatch.fnmatchcase(rel, p):
            return True
    return False

def compile_rules(pats):
    """Turn the skip rules into fast lookups, so checking a file costs a few set and regex tests."""
    names, rel_exact, anchored, wild, rel_wild = set(), set(), set(), [], []
    for p in pats:
        p = p.strip().lower()
        if not p:
            continue
        if p.startswith("/"):
            anchored.add(p[1:].rstrip("/"))
            continue
        w = any(c in p for c in "*?[")
        if "/" in p:
            if w:
                rel_wild.append(fnmatch.translate(p))
            else:
                rel_exact.add(p)
        elif w:
            wild.append(fnmatch.translate(p))
        else:
            names.add(p)
    wre = re.compile("|".join(wild)) if wild else None
    rre = re.compile("|".join(rel_wild)) if rel_wild else None

    def match(name_l, rel_l):
        return (name_l in names or rel_l in anchored or rel_l in rel_exact
                or (wre is not None and wre.match(name_l) is not None)
                or (rre is not None and rre.match(rel_l) is not None))
    return match

def rules():
    return list(state.SETTINGS["excludes"]) + (JUNK if state.SETTINGS.get("skip_junk", True) else [])

JUNK = [
    "/Windows", "/Windows.old", "/Program Files", "/Program Files (x86)", "/ProgramData", "/Recovery",
    "/$Recycle.Bin", "/System Volume Information", "/$WinREAgent", "/MSOCache", "/PerfLogs", "/Config.Msi",
    "/Users/Default", "/Users/All Users", "/Users/Public", "/Users/Default User", "/Documents and Settings",
    "node_modules", ".git", ".svn", "__pycache__", ".venv", "venv", ".cache", ".gradle", ".m2", ".npm",
    ".nuget", "AppData", "Temp", "tmp", "Cache", "Caches", "$RECYCLE.BIN",
    "*.tmp", "*.temp", "*.part", "*.crdownload", "~$*", "Thumbs.db", "desktop.ini", ".DS_Store",
    "pagefile.sys", "hiberfil.sys", "swapfile.sys", "ntuser.dat*", "*.pyc",
]

RULE_PRESETS = [
    {"key": "developer", "label": "Developer build folders", "desc": "dist, build, target, out, .next, .idea, coverage",
     "rules": ["dist", "build", "target", "out", ".next", ".idea", "coverage", ".pytest_cache", ".mypy_cache"]},
    {"key": "logs", "label": "Logs and backup leftovers", "desc": "*.log, *.bak, *.old, *.swp, *.dmp",
     "rules": ["*.log", "*.bak", "*.old", "*.swp", "*.dmp"]},
    {"key": "installers", "label": "Installers and disk images", "desc": "*.iso, *.msi, *.dmg, *.img",
     "rules": ["*.iso", "*.msi", "*.dmg", "*.img"]},
    {"key": "videos", "label": "Videos", "desc": "*.mp4, *.mkv, *.avi, *.mov, *.wmv",
     "rules": ["*.mp4", "*.mkv", "*.avi", "*.mov", "*.wmv"]},
    {"key": "downloads", "label": "Downloads folder", "desc": "Users/*/Downloads",
     "rules": ["Users/*/Downloads"]},
]
