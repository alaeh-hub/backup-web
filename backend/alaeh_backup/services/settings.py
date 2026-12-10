"""Settings services for the backup runtime."""
from . import filesystem
import os
import re

def check_webhook(url):
    """A webhook must be https, except to this PC or a private network address; cloud-metadata (link-local) addresses
    are never allowed, so a saved URL cannot be used to reach them."""
    import ipaddress
    from urllib.parse import urlsplit
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("Webhook must start with http:// or https://")
    host = p.hostname.lower()
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None and (ip.is_link_local or ip.is_multicast or ip.is_unspecified):
        raise ValueError("That webhook address is not allowed")
    local = host == "localhost" or (ip is not None and (ip.is_loopback or ip.is_private))
    if p.scheme == "http" and not local:
        raise ValueError("Webhook must use https:// unless it points to this PC or your own network")

def is_unc(p):
    return str(p).strip().startswith(("\\\\", "//"))

def clean_settings(b):
    s = {}
    def clean_path(x):
        x = str(x).strip()
        if not x:
            return ""
        if is_unc(x):
            raise ValueError("Network paths (\\\\server\\share) are not allowed. Use a drive letter.")
        return os.path.normpath(x)
    paths = lambda k: filesystem.unique_paths(clean_path(x) for x in b.get(k, []))
    s["sources"], s["destinations"] = paths("sources"), paths("destinations")
    for src in s["sources"]:
        ns = os.path.normcase(os.path.abspath(src))
        for d in s["destinations"]:
            nd = os.path.normcase(os.path.abspath(d))
            if ns == nd or ns.startswith(nd.rstrip(os.sep) + os.sep):
                raise ValueError(f"The folder to scan {src} is the backup location {d} or inside it. Choose a folder outside it.")
    seen_rules = {}
    for x in b.get("excludes", []):
        x = str(x).strip()
        if len(x) > 260:
            raise ValueError("A rule is too long (260 characters at most): " + x[:40] + "...")
        if x:
            seen_rules.setdefault(x.lower(), x)            # the same rule twice, in any case, is kept once
    if len(seen_rules) > 500:
        raise ValueError("Too many rules (500 at most).")
    s["excludes"] = list(seen_rules.values())
    s["whole_pc"] = bool(b.get("whole_pc", True))
    s["skip_junk"] = bool(b.get("skip_junk", True))
    s["new_files"] = "include" if b.get("new_files") == "include" else "review"
    s["max_size_mb"] = max(0, int(b.get("max_size_mb") or 0))
    s["versions"] = 0
    s["keep_versions"] = min(20, max(0, int(b.get("keep_versions") or 0)))
    s["alert_low_space_pct"] = min(90, max(0, int(b.get("alert_low_space_pct") or 0)))
    s["alert_stale_days"] = min(365, max(0, int(b.get("alert_stale_days") or 0)))
    s["compress"] = bool(b.get("compress"))
    sc = b.get("schedule") or {}
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(sc.get("time", ""))):
        raise ValueError("Schedule time must look like 22:00")
    s["schedule"] = {"enabled": bool(sc.get("enabled")), "time": sc["time"],
                     "days": sorted({int(x) for x in sc.get("days", []) if 0 <= int(x) <= 6})}
    s["auto_scan_minutes"] = max(0, int(b.get("auto_scan_minutes") or 0))
    w = str(b.get("webhook") or "").strip()
    if w:
        check_webhook(w)
    s["webhook"] = w
    s["update_check"] = bool(b.get("update_check", True))
    s["deep_check"] = bool(b.get("deep_check"))
    s["reuse_drive_copies"] = bool(b.get("reuse_drive_copies", True))
    return s



