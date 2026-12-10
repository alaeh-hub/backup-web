"""Explain why a path would be skipped by a scan."""
import os

from alaeh_backup import state
from . import filesystem
from .rules import JUNK, compile_rules


def explain_skip(path):
    """Say whether a scan would skip `path`, and which rule does it. Uses the same matcher as the scan, so the
    answer is what the scan really does. Rules are checked against every folder name on the way down, because
    a skipped folder hides everything inside it."""
    p = os.path.normpath(str(path).strip().strip('"'))
    _, tail = os.path.splitdrive(p)
    parts = [x for x in tail.split(os.sep) if x]
    roots = []                                              # a scan only looks at names below the folder it was given
    for src in filesystem.sources():
        if os.path.splitdrive(p)[0].lower() == os.path.splitdrive(src)[0].lower():
            r = os.path.relpath(p, src)
            if r != "." and not r.startswith(".."):
                roots.append([x for x in r.split(os.sep) if x])
    if not roots:
        roots = [parts]                                     # not under a scanned folder: judge it from the top of its drive
    tiers = [(r, "yours") for r in state.SETTINGS["excludes"]] + ([(r, "built-in") for r in JUNK] if state.SETTINGS.get("skip_junk", True) else [])
    for rule, origin in tiers:
        m = compile_rules([rule])
        for chain in roots:
            for k in range(len(chain)):
                if m(chain[k].lower(), "/".join(chain[:k + 1]).lower()):
                    return {"skipped": True, "rule": rule, "origin": origin, "matched": chain[k],
                            "inside": k < len(chain) - 1}
    maxb = int(state.SETTINGS.get("max_size_mb") or 0) * 1048576
    try:
        if maxb and os.path.isfile(p) and os.path.getsize(p) > maxb:
            return {"skipped": True, "rule": f"Largest file to back up ({state.SETTINGS['max_size_mb']} MB)", "origin": "size",
                    "matched": parts[-1] if parts else "", "inside": False}
    except OSError:
        pass
    return {"skipped": False}
