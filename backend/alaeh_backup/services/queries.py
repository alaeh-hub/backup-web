"""Queries services."""
from . import filesystem
from . import formatting
from . import jobs
from . import network
from . import persistence
from alaeh_backup import state
from datetime import datetime
from datetime import timedelta
from pathlib import Path
import agent as agent_mod
import heapq
import os
import re
import smartsearch
import time

CATEGORIES = {
    "documents": ("Documents", "doc docx txt rtf odt md pdf pages wpd"),
    "spreadsheets": ("Spreadsheets", "xls xlsx xlsm xlsb csv ods numbers"),
    "presentations": ("Presentations", "ppt pptx pps ppsx odp key"),
    "email": ("Email", "pst eml msg mbox"),
    "pictures": ("Pictures", "jpg jpeg png gif bmp tif tiff webp heic heif raw cr2 nef arw svg"),
    "design": ("Design and CAD", "psd ai indd dwg dxf sketch fig xd"),
    "videos": ("Videos", "mp4 mov avi mkv wmv flv webm m4v mpg mpeg"),
    "music": ("Music", "mp3 wav flac aac m4a ogg wma"),
    "databases": ("Databases and backups", "mdb accdb sql sqlite db bak mdf"),
    "archives": ("Archives", "zip rar 7z tar gz bz2 xz"),
    "installers": ("Installers and disk images", "exe msi msix iso dmg apk"),
    "other": ("Other", ""),
}

TYPE_EXT = {"." + e: k for k, (_, exts) in CATEGORIES.items() for e in exts.split()}

OFFICE_CATS = {"documents", "spreadsheets", "presentations", "email"}

PRESETS = {
    "office": {"label": "Office PC",
               "desc": "Desktop, Documents and Pictures folders, plus Word, Excel, PowerPoint, PDF and email files anywhere.",
               "folders": {"desktop", "documents", "pictures", "my documents", "my pictures"}, "cats": OFFICE_CATS},
    "documents": {"label": "Documents only",
                  "desc": "Only Word, Excel, PowerPoint, PDF and email files, and the Desktop and Documents folders.",
                  "folders": {"desktop", "documents", "my documents"}, "cats": OFFICE_CATS},
    "everything": {"label": "Everything",
                   "desc": "Every file that is not system or junk.", "all": True},
}

_KIND_POINTS = {"documents": 25, "spreadsheets": 25, "presentations": 22, "design": 22, "email": 20, "databases": 18,
                "pictures": 15, "videos": 8, "music": 5, "archives": 3, "installers": -10, "other": 0}

_PLACES = (("documents", 15, "In Documents"), ("desktop", 15, "On the Desktop"), ("pictures", 10, "In Pictures"),
           ("onedrive", 10, "In OneDrive"), ("downloads", 3, ""))

GROUP_LIMIT = 500                        # items listed per PC, so one big PC never pushes another PC's files off the list

ALERT_EVERY = [0.0]


def cat_of(path):
    return TYPE_EXT.get(os.path.splitext(path)[1].lower(), "other")

def importance(f, now=None):
    """(score, reason): recently used files of the kinds people keep, in the places people keep them, score highest."""
    now = now or time.time()
    mt, at = f.get("mtime") or 0, f.get("atime") or 0
    used = max(mt, at) if at - mt > 3600 else mt                    # an open that is later than the last edit counts too
    days = max(0.0, (now - used) / 86400)
    pts = 50 if days < 1 else 42 if days < 7 else 32 if days < 30 else 20 if days < 90 else 8 if days < 365 else 0
    verb = "Opened" if used != mt else "Edited"
    when = ("today" if days < 1 else "this week" if days < 7 else "this month" if days < 30 else "in the last 3 months" if days < 90
            else "this year" if days < 365 else "")
    kind = cat_of(f["path"])
    pts += _KIND_POINTS.get(kind, 0)
    low = f["path"].lower().replace("\\", "/")
    place = ""
    for key, p_, text in _PLACES:
        if f"/{key}/" in low:
            pts += p_
            place = text
            break
    size = f.get("size") or 0
    if size > 2e9:
        pts -= 10
    elif size < 1024:
        pts -= 5
    bits = [f"{verb} {when}" if when else "", CATEGORIES[kind][0] if kind != "other" else "", place]
    return pts, ", ".join(b for b in bits if b)

def preset_wants(preset, f):
    if preset.get("all"):
        return True
    if cat_of(f["path"]) in preset["cats"]:
        return True
    parts = {x.lower() for x in Path(f["path"]).parts[:-1]}
    return bool(parts & preset["folders"])

def labels(srcs=None):
    """A folder name on the backup drive for each scanned folder. Never '.', '..' or a Windows device name."""
    out, used = {}, set()
    for s in (srcs if srcs is not None else filesystem.sources()):
        base = Path(s).name or s.replace(":", "").strip("\\/") or "root"
        base = re.sub(r'[<>:"/\\|?*]', "_", base).strip(" .") or "root"
        if base.upper() in filesystem.RESERVED:
            base = "_" + base
        name, n = base, 2
        while name.lower() in used:
            name, n = f"{base}_{n}", n + 1
        used.add(name.lower())
        out[s] = name
    return out

def status(f, ds):
    b = f.get("backed") or {}
    if not any(d in b for d in ds):
        return "new"
    ok = all(d in b and b[d]["size"] == f["size"] and b[d]["mtime"] == f["mtime"] for d in ds)
    return "backed_up" if ok else "modified"

def is_pending(f, ds):
    return bool(f["selected"]) and not f.get("stale") and status(f, ds) != "backed_up"

def filtered(a):
    sq = smartsearch.Query(a.get("q") or "")
    out = _filtered(a, sq, False)
    if not out and sq.can_fuzzy:                           # nothing matched: forgive a typo or two
        out = _filtered(a, sq, True)
    return out

def _filtered(a, sq, fuzzy):
    ds = state.SETTINGS["destinations"]
    st, ext = a.get("status") or "all", (a.get("ext") or "").lower()
    cat = a.get("cat") or ""
    a_sel = bool(a.get("sel"))
    dest = a.get("dest") or ""
    pc = a.get("pc") or ""
    out = []
    with state.LOCK:
        files = list(state.INDEX.values())
        if st == "has_backup":
            files += list(state.GONE.values())      # deleted from the PC, still restorable from the backup
    for f in files:
        if not sq.empty and not sq.match(f["path"], f["size"], os.path.splitext(f["rel"])[1], fuzzy):
            continue
        if ext and (os.path.splitext(f["rel"])[1].lower() or "(none)") != ext:
            continue
        if cat and cat_of(f["path"]) != cat:
            continue
        if a_sel and not f["selected"]:
            continue
        if pc and filesystem.pc_key(f) != pc:
            continue
        s = status(f, ds)
        rv = not f.get("reviewed", True)
        if st == "review":
            if not rv:
                continue
        elif st == "skipped":
            if f["selected"] or rv:
                continue
        elif st == "has_backup":
            if not f["backed"] or (dest and dest not in f["backed"]):
                continue
        elif st != "all" and s != st:
            continue
        out.append((f, s))
    return out

def _explore(path):
    """One level of the scanned tree: the subfolders (with totals) and the files directly in `path`."""
    ds = state.SETTINGS["destinations"]
    nt = os.name == "nt"
    pre = path.rstrip("\\/") + os.sep if path else ""
    folders_, files_ = {}, []
    with state.LOCK:
        items = list(state.INDEX.values())
    for f in items:
        p = f["path"]
        if path:
            if not (p.startswith(pre) or (nt and p.lower().startswith(pre.lower()))):
                continue
            rest = p[len(pre):]
            if os.sep in rest:
                name = rest.split(os.sep)[0]
                fp = pre + name
            else:
                files_.append(f)
                continue
        else:
            name = fp = f["src"]
        a = folders_.setdefault(fp, {"name": name, "path": fp, "files": 0, "bytes": 0, "selected": 0, "review": 0})
        a["files"] += 1
        a["bytes"] += f["size"]
        a["selected"] += 1 if f["selected"] else 0
        a["review"] += 0 if f.get("reviewed", True) else 1
    parent = None
    if path:
        src = next((x for x in filesystem.all_sources() if path.lower().startswith(x.lower().rstrip("\\/"))), "")
        parent = str(Path(path).parent) if os.path.normcase(path.rstrip("\\/")) != os.path.normcase(src.rstrip("\\/")) else ""
        if parent == path:
            parent = ""
    rows = sorted(files_, key=lambda f: f["path"].lower())[:500]
    return dict(
        path=path, parent=parent, total_files=len(files_),
        folders=sorted(folders_.values(), key=lambda x: -x["bytes"]),
        files=[{"id": f["id"], "path": f["path"], "size": f["size"], "mtime": f["mtime"], "selected": f["selected"],
                "review": not f.get("reviewed", True), "status": status(f, ds)} for f in rows])

def _collapsed(pred, pc=None):
    """The files matching `pred`, collapsed: a folder where every file matches is one item (open it to look
    inside); matching files that sit in a mixed folder are listed one by one. Every item says which PC it is on, and
    `pcs` sums them up per PC (this PC first), so the app can show one group per PC. `pc` keeps only that PC's items."""
    with state.LOCK:
        items = [f for f in state.INDEX.values() if pc is None or filesystem.pc_key(f) == pc]
    dtot, direct = {}, {}
    for f in items:                                   # one cheap pass per file, by its own folder
        d = os.path.dirname(f["path"])
        a = dtot.get(d)
        if a is None:
            a = dtot[d] = [0, 0, 0, f["src"]]
        a[0] += 1
        if pred(f):
            a[1] += 1
            a[2] += f["size"]
            direct.setdefault(d, []).append(f)
    tot, kids = {}, {}
    for d, (c, n, b, src) in dtot.items():            # then roll the totals up through the (far fewer) folders
        stop = os.path.normcase(src.rstrip("\\/"))
        while True:
            a = tot.setdefault(d, [0, 0, 0])
            a[0] += c
            a[1] += n
            a[2] += b
            up = os.path.dirname(d)
            if os.path.normcase(d.rstrip("\\/")) == stop or up == d:
                break
            kids.setdefault(up, set()).add(d)
            d = up
    out = []
    names = {}                                        # the name a paired PC had when it was scanned, for one unpaired since
    for fl in direct.values():
        for f in fl:
            if f.get("remote"):
                names.setdefault(f["remote"]["pc"], f["remote"].get("name"))

    def visit(d, root, key):
        t, n, b = tot.get(d, [0, 0, 0])
        if not n:
            return
        if not root and n == t:
            out.append({"kind": "folder", "path": d, "name": os.path.basename(d.rstrip("\\/")) or d,
                        "files": n, "bytes": b, "pc": key})
            return
        for c in kids.get(d, ()):
            visit(c, False, key)
        for f in direct.get(d, ()):
            out.append({"kind": "file", "path": f["path"], "name": os.path.basename(f["path"]), "id": f["id"],
                        "files": 1, "bytes": f["size"], "parent": d, "pc": filesystem.pc_key(f)})

    for src, key in filesystem.source_pcs().items():
        visit(src, True, key)
    out.sort(key=lambda x: -x["bytes"])
    groups = {}
    for it in out:
        g = groups.get(it["pc"])
        if g is None:
            g = groups[it["pc"]] = {**filesystem.pc_card(it["pc"], names.get(it["pc"])), "count": 0, "files": 0, "bytes": 0, "listed": 0}
        g["count"] += 1
        g["files"] += it["files"]
        g["bytes"] += it["bytes"]
    shown = []
    for it in out:                                    # biggest first, at most GROUP_LIMIT per PC
        g = groups[it["pc"]]
        if g["listed"] < GROUP_LIMIT:
            g["listed"] += 1
            shown.append(it)
    pcs = sorted(groups.values(), key=lambda g: (not g["this"], g["name"].lower()))
    return dict(items=shown, count=len(out), files=sum(i["files"] for i in out),
                bytes=sum(i["bytes"] for i in out), pcs=pcs)

def searched(pred, q):
    """`pred` narrowed to the files a smart search matches (the same search the lists use), forgiving a typo when
    nothing matches exactly. An empty search keeps `pred` as it is."""
    if not q:
        return pred
    sq = smartsearch.Query(q)
    if sq.empty:
        return pred
    hit = lambda f, fuzzy: pred(f) and sq.match(f["path"], f["size"], os.path.splitext(f["rel"])[1], fuzzy)
    with state.LOCK:
        exact = any(hit(f, False) for f in state.INDEX.values())
    return (lambda f: hit(f, False)) if exact or not sq.can_fuzzy else (lambda f: hit(f, True))

def fresh_pcs(d):
    """The cached list with each PC's name and reachability as they are now (they change without the file list changing)."""
    return {**d, "pcs": [{**g, **filesystem.pc_card(g["key"], g["name"])} for g in d["pcs"]]}

def _suggested(limit=20):
    """The new files most worth backing up, best first, each with the reason it was picked."""
    with state.LOCK:
        cand = [f for f in state.INDEX.values() if not f.get("reviewed", True) and not f.get("stale")]
    now = time.time()
    scored = sorted(((importance(f, now), f) for f in cand), key=lambda x: -x[0][0])
    top, per = [], {}
    for x in scored:                                  # the best `limit` of each PC, so every PC gets its own suggestions
        if x[0][0] < 50:
            break
        k = filesystem.pc_key(x[1])
        if per.get(k, 0) < limit:
            per[k] = per.get(k, 0) + 1
            top.append(x)
    return dict(total=len(cand), items=[{"id": f["id"], "path": f["path"], "name": os.path.basename(f["path"]),
                                         "parent": os.path.dirname(f["path"]), "bytes": f["size"], "score": sc, "reason": why,
                                         "pc": filesystem.pc_key(f)}
                                        for (sc, why), f in top])

def _ago(t, now):
    d = max(0.0, (now - t) / 86400)
    return "today" if d < 1 else "this week" if d < 7 else "this month" if d < 30 else "in the last 3 months" if d < 90 else "this year"

def _standard_folders(now):
    """Places people keep their files, and the folders inside them that changed lately. Folder names only: nothing is read."""
    home = Path.home()
    names = ["Desktop", "Documents", "Pictures", "Videos", "Music", "Downloads"]
    roots = [home / n for n in names]
    for k in ("OneDrive", "OneDriveCommercial", "OneDriveConsumer"):
        v = os.environ.get(k)
        if v:
            roots.append(Path(v))
    out, seen = [], set()
    for r in roots:
        if not r.is_dir() or os.path.normcase(str(r)) in seen:
            continue
        seen.add(os.path.normcase(str(r)))
        out.append({"path": str(r), "reason": "Standard folder"})
    active = []
    for r in roots[:2] + roots[6:]:                           # Desktop, Documents, OneDrive: folders inside that changed lately
        try:
            with os.scandir(r) as it:
                for e in it:
                    if e.name.startswith(".") or e.name.lower() in agent_mod.DENY_NAMES or not e.is_dir(follow_symlinks=False):
                        continue
                    if getattr(e, "is_junction", lambda: False)():
                        continue
                    mt = e.stat().st_mtime
                    if now - mt < 90 * 86400:
                        active.append((mt, e.path))
        except OSError:
            pass
    for mt, path in sorted(active, reverse=True)[:6]:
        if os.path.normcase(path) not in seen:
            seen.add(os.path.normcase(path))
            out.append({"path": path, "reason": f"Changed {_ago(mt, now)}"})
    return out

def _quick_picks():
    now = time.time()
    with state.LOCK:
        files = [f for f in state.INDEX.values() if not f.get("stale") and not f.get("remote")]
    folders = {}
    for f in files:
        mt, at = f.get("mtime") or 0, f.get("atime") or 0
        used = max(mt, at) if at - mt > 3600 else mt
        if now - used < 30 * 86400:
            d = os.path.dirname(f["path"])
            n, last = folders.get(d, (0, 0))
            folders[d] = (n + 1, max(last, used))
    top_dirs = sorted(folders.items(), key=lambda x: (-x[1][0], -x[1][1]))[:6]
    scored = sorted(((importance(f, now), f) for f in files), key=lambda x: -x[0][0])[:8]
    return dict(
        suggest=_standard_folders(now),
        used_folders=[{"path": d, "files": n, "reason": f"{n:,} file{'s' if n != 1 else ''} used this month"} for d, (n, _) in top_dirs],
        used_files=[{"id": f["id"], "path": f["path"], "name": os.path.basename(f["path"]), "bytes": f["size"], "reason": why,
                     "selected": int(f.get("selected") or 0)} for (sc, why), f in scored if sc >= 50])

def _types():
    agg = {k: {"key": k, "name": v[0], "files": 0, "bytes": 0, "selected": 0, "review": 0} for k, v in CATEGORIES.items()}
    with state.LOCK:
        items = list(state.INDEX.values())
    for f in items:
        a = agg[cat_of(f["path"])]
        a["files"] += 1
        a["bytes"] += f["size"]
        a["selected"] += 1 if f["selected"] else 0
        a["review"] += 0 if f.get("reviewed", True) else 1
    return [a for a in sorted(agg.values(), key=lambda x: -x["bytes"]) if a["files"]]

def _biggest():
    """The folders holding the most data (counting the files directly inside) and the largest single files."""
    ds = state.SETTINGS["destinations"]
    with state.LOCK:
        items = list(state.INDEX.values())
    dirs = {}
    for f in items:
        d = os.path.dirname(f["path"])
        a = dirs.setdefault(d, {"dir": d, "files": 0, "bytes": 0, "selected": 0, "review": 0})
        a["files"] += 1
        a["bytes"] += f["size"]
        a["selected"] += 1 if f["selected"] else 0
        a["review"] += 0 if f.get("reviewed", True) else 1
    top = heapq.nlargest(30, items, key=lambda f: f["size"])
    return dict(
        folders=heapq.nlargest(30, dirs.values(), key=lambda x: x["bytes"]),
        files=[{"id": f["id"], "path": f["path"], "size": f["size"], "mtime": f["mtime"], "selected": f["selected"],
                "review": not f.get("reviewed", True), "status": status(f, ds)} for f in top])

def _stats_core():
    ds = state.SETTINGS["destinations"]
    with state.LOCK:
        fl = list(state.INDEX.values())
    r = dict(files=len(fl), total_bytes=0, selected_files=0, selected_bytes=0, pending_files=0,
             pending_bytes=0, backed_files=0, backed_bytes=0, new_files=0, review_files=0, review_bytes=0,
             skipped_files=0, skipped_bytes=0, pc_name=state.PC["name"], pc_named=bool(state.PC.get("named")))
    folders_ = {}
    for f in fl:
        s, sz = status(f, ds), f["size"]
        r["total_bytes"] += sz
        if not f.get("reviewed", True):
            r["review_files"] += 1
            r["review_bytes"] += sz
        elif not f["selected"]:
            r["skipped_files"] += 1
            r["skipped_bytes"] += sz
        if f["selected"]:
            r["selected_files"] += 1
            r["selected_bytes"] += sz
            if s != "backed_up" and not f.get("stale"):
                r["pending_files"] += 1
                r["pending_bytes"] += sz
        if s == "backed_up":
            r["backed_files"] += 1
            r["backed_bytes"] += sz
        if s == "new":
            r["new_files"] += 1
        top = f["rel"].replace("/", os.sep).split(os.sep)
        k = f"{f['label']}/{top[0]}" if len(top) > 1 else f["label"]
        folders_[k] = folders_.get(k, 0) + sz
    days = {}
    today = datetime.now().date()
    for h in state.HISTORY:
        days[h["at"][:10]] = days.get(h["at"][:10], 0) + h["copied_bytes"]
    r["offline_pcs"] = network.offline_pcs(fl)
    r["history"] = [{"day": (today - timedelta(days=i)).strftime("%m-%d"),
                     "bytes": days.get((today - timedelta(days=i)).isoformat(), 0)} for i in range(13, -1, -1)]
    r["largest_files"] = [{"id": f["id"], "path": f["path"], "size": f["size"]} for f in heapq.nlargest(10, fl, key=lambda f: f["size"])]
    r["largest_folders"] = [{"name": k, "size": v} for k, v in sorted(folders_.items(), key=lambda x: -x[1])[:10]]
    return r

def compute_alerts(core):
    """What needs the owner's attention: a missing or full drive, no recent backup, a failed check or backup."""
    ds, out = state.SETTINGS["destinations"], []
    for d in ds:
        info, saved = filesystem.volume_info(d), state.SETTINGS.get("dest_vols", {}).get(d)
        if saved and info and info[1] != saved:
            out.append(dict(key="drive:" + d, level="error", title="A different drive is on the backup location",
                            text=f"{d} is now a drive called {info[0] or 'with no name'}, not the one used before. If it is your new backup drive, choose Use this drive in Settings.", go="settings"))
            continue
        if (saved and (not info or info[1] != saved)) or filesystem.existing_ancestor(d) is None:
            out.append(dict(key="drive:" + d, level="error", title="Backup drive not connected",
                            text=f"{d} cannot be found. Plug the drive in so the next backup can run.", go="settings"))
            continue
        u = filesystem.disk(d)
        if not u or not u["total"]:
            continue
        pct, lim = u["free"] / u["total"] * 100, int(state.SETTINGS.get("alert_low_space_pct") or 0)
        if core["pending_bytes"] > u["free"]:
            out.append(dict(key="space:" + d, level="error", title="Not enough room for the next backup",
                            text=f"{formatting.fmt(core['pending_bytes'])} is waiting but {d} has only {formatting.fmt(u['free'])} free.", go="settings"))
        elif lim and pct < lim:
            out.append(dict(key="low:" + d, level="warn", title="Backup drive is almost full",
                            text=f"{d} has {formatting.fmt(u['free'])} free ({pct:.0f}% of {formatting.fmt(u['total'])}).", go="settings"))
    days = int(state.SETTINGS.get("alert_stale_days") or 0)
    if days and core["selected_files"]:
        last = state.META.get("last_backup")
        try:
            age = (datetime.now() - datetime.fromisoformat(last)).days if last else None
        except ValueError:
            age = None
        if age is None or age >= days:
            out.append(dict(key="stale", level="warn", title="No recent backup",
                            text=("Nothing has been backed up yet." if age is None else f"The last backup was {age} days ago.") + " Click Back up now.", go="dashboard"))
    if state.HISTORY and state.HISTORY[-1].get("failed"):
        out.append(dict(key="failed:" + state.HISTORY[-1]["at"], level="warn", title="Some files failed to back up",
                        text=f"{state.HISTORY[-1]['failed']} files could not be copied on {state.HISTORY[-1]['at']}. See the Logs for why.", go="logs"))
    lv = state.META.get("last_verify")
    if lv and lv.get("bad"):
        out.append(dict(key="verify:" + lv["at"], level="warn", title="The last check found problems",
                        text=f"{lv['bad']} backup copies were missing or damaged on {lv['at']}. They will be copied again on the next backup.", go="logs"))
    return out

def alert_check():
    """Send each new warning to the webhook once a day, so a full or missing drive is not noticed too late."""
    if time.time() - ALERT_EVERY[0] < 600 or not state.SETTINGS.get("webhook"):
        return
    ALERT_EVERY[0] = time.time()
    filesystem.refresh_destinations()
    core = persistence.memo(("stats", tuple(state.SETTINGS["destinations"])), _stats_core)
    today = datetime.now().date().isoformat()
    sent = {k: v for k, v in state.META.get("alerted", {}).items() if v == today}      # yesterday's are forgotten, so they can come back
    fresh = [a for a in compute_alerts(core) if a["key"] not in sent]
    for a in fresh:
        sent[a["key"]] = today
        jobs.notify(f"{a['title']}: {a['text']}")
    if fresh or sent != state.META.get("alerted"):
        state.META["alerted"] = sent
        persistence.write_json("meta.json", state.META)
