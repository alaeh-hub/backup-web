"""Filesystem services."""
import os
import string
from . import hashing
from . import jobs
from . import persistence
from alaeh_backup import state
from datetime import datetime
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
import drivecopies
import hashlib
import json
import re
import remote
import shutil
import time
from . import network

def unique_paths(paths):
    """Folders in their order, each once: on Windows C:\\Docs, c:\\docs and C:/Docs/ are the same folder."""
    out, seen = [], set()
    for p in paths:
        if not p:
            continue
        k = os.path.normcase(os.path.normpath(p))
        if k not in seen:
            seen.add(k)
            out.append(p)
    return out

def fixed_drives():
    if os.name != "nt":
        return ["/"]
    import ctypes
    return [f"{c}:\\" for c in string.ascii_uppercase
            if os.path.exists(f"{c}:\\") and ctypes.windll.kernel32.GetDriveTypeW(f"{c}:\\") == 3]


def fid_of(path):
    return hashlib.sha1(path.encode("utf8", "surrogatepass")).hexdigest()[:12]

def sources():
    """Folders to scan: every internal drive in whole-PC mode, otherwise the folders chosen in Settings."""
    return fixed_drives() if state.SETTINGS.get("whole_pc", True) else state.SETTINGS["sources"]

def volume_info(path):
    """(name, serial) of the drive that holds `path`, or None. The serial stays the same if Windows changes the letter."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        root = os.path.splitdrive(os.path.abspath(path))[0] + "\\"
        name, serial = ctypes.create_unicode_buffer(261), ctypes.c_uint32()
        ok = ctypes.windll.kernel32.GetVolumeInformationW(root, name, 261, ctypes.byref(serial), None, None, None, 0)
        return (name.value, f"{serial.value:08X}") if ok else None
    except Exception:
        return None

def drive_change(d):
    """A different drive than the remembered one is on this backup location right now: {'name': its label}, else None.
    (A drive that is simply not plugged in is not a change: there is nothing to switch to.)"""
    saved, info = state.SETTINGS.get("dest_vols", {}).get(d), volume_info(d)
    if saved and info and info[1] != saved:
        return {"name": info[0]}
    return None

def use_new_drive(d):
    """The person confirmed that the drive now on `d` is the backup drive from here on. Its serial replaces the old one,
    and every file stops counting as backed up there, so the next backup copies to it from the start. A copy that is
    already in its place on the drive (a drive that was reformatted but still holds the files) is found and kept."""
    info = volume_info(d)
    if not info:
        raise ValueError("That drive is not connected right now.")
    with state.LOCK:
        state.SETTINGS.setdefault("dest_vols", {})[d] = info[1]
        n = 0
        for f in list(state.INDEX.values()) + list(state.GONE.values()):
            if d in (f.get("backed") or {}):
                f["backed"].pop(d)
                n += 1
        state._PCF.clear()
        persistence.mark()
    persistence.write_json("settings.json", state.SETTINGS)
    persistence.write_json("gone.json", state.GONE)
    persistence.log("info", "settings", f"{d} is now the backup drive ({info[0] or 'no name'}). {n:,} files will be copied to it again.")
    return n

def refresh_destinations(force=False):
    """Follow a backup drive that Windows gave another letter. A different drive on the old letter is never used."""
    if os.name != "nt" or (not force and time.time() - state._RESOLVED[0] < 5):
        return
    state._RESOLVED[0] = time.time()
    vols = state.SETTINGS.setdefault("dest_vols", {})
    changed, moved = False, {}
    for d in list(state.SETTINGS["destinations"]):
        info, saved = volume_info(d), vols.get(d)
        if saved is None:
            if info:
                vols[d], changed = info[1], True      # first time seen: remember which drive this is
            continue
        if info and info[1] == saved:
            continue
        for c in string.ascii_uppercase:              # gone, or another drive on that letter: look for the saved one
            r = f"{c}:\\"
            i2 = volume_info(r) if os.path.exists(r) else None
            if i2 and i2[1] == saved:
                moved[d] = os.path.normpath(r + os.path.splitdrive(d)[1].lstrip("\\/"))
                break
    if moved:
        with state.LOCK:
            state.SETTINGS["destinations"] = [moved.get(d, d) for d in state.SETTINGS["destinations"]]
            for old, new in moved.items():
                vols[new] = vols.pop(old)
                for f in list(state.INDEX.values()) + list(state.GONE.values()):
                    if old in f.get("backed", {}):
                        f["backed"][new] = f["backed"].pop(old)
            state._PCF.clear()
            persistence.mark()
        for old, new in moved.items():
            persistence.log("info", "drive", f"The backup drive {old} is now {new}. Using {new}.")
        changed = True
    if changed:
        persistence.write_json("settings.json", state.SETTINGS)

def existing_ancestor(p):
    p = Path(p)
    while not p.exists():
        if p.parent == p:
            return None
        p = p.parent
    return p

def disk(path):
    a = existing_ancestor(path)
    if a is None:
        return None
    try:
        u = shutil.disk_usage(a)
        return {"free": u.free, "total": u.total}
    except OSError:
        return None

def read_json_at(path):
    try:
        return json.loads(Path(path).read_text("utf8"))
    except (OSError, ValueError):
        return None

def _folder_name(name):
    base = re.sub(r'[<>:"/\\|?*\s]+', "_", str(name)).strip("._") or "PC"
    return "_" + base if base.split(".")[0].upper() in RESERVED else base

def write_json_at(path, obj):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1), "utf8")
    os.replace(tmp, path)

def folder_for(dest, pid, name, user="", create=False):
    """The folder on `dest` that belongs to the PC with this id. One PC has exactly one folder on a drive, whichever PC
    wrote into it: the pc-id.json inside says whose it is, so a PC is found again even if it was renamed, and two PCs
    with the same name never share a folder."""
    pid = str(pid)
    key = dest if pid == state.PC["id"] else (dest, pid)
    hit = state._PCF.get(key)
    if isinstance(hit, str):
        return hit
    if isinstance(hit, tuple) and not create:
        return hit[0]                                 # a folder that does not exist yet: remembered so a scan does not look again
    try:
        kids = [e for e in os.scandir(dest) if not e.name.startswith(".")]
    except OSError:
        kids = []
    for e in kids:
        try:
            if not e.is_dir(follow_symlinks=False):
                continue
        except OSError:
            continue
        idf = Path(e.path) / "pc-id.json"
        data = read_json_at(idf)
        if isinstance(data, dict) and data.get("id") == pid:
            if create and (data.get("name") != str(name) or (user and data.get("user") != user)):
                data["name"] = str(name)
                if user:
                    data["user"] = user
                try:
                    write_json_at(idf, data)           # keep the name current if the PC was renamed
                except OSError:
                    pass
            state._PCF[key] = e.name
            return e.name
    base = _folder_name(name)
    for cand in (base, f"{base}-{pid[:6]}"):
        idf = Path(dest) / cand / "pc-id.json"
        if idf.exists():
            continue                                  # another PC's folder
        if not create:
            state._PCF[key] = (cand,)
            return cand
        idf.parent.mkdir(parents=True, exist_ok=True)
        write_json_at(idf, {"id": pid, "name": str(name), "user": user,
                            "first_backup": datetime.now().isoformat(timespec="seconds")})
        state._PCF[key] = cand
        return cand
    raise RuntimeError(f"Folder name clash for {name} on {dest}")

def pc_folder(dest, create=False):
    """Folder name for this PC on `dest`."""
    return folder_for(dest, state.PC["id"], state.PC["name"], os.environ.get("USERNAME", ""), create)

def clean_pc_name(raw):
    """The name the person typed, tidied (one space between words), or a ValueError that says what to fix."""
    name = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not name:
        raise ValueError("Type a name for this PC.")
    if len(name) > MAX_PC_NAME:
        raise ValueError(f"Use {MAX_PC_NAME} characters or fewer.")
    if any(ord(c) < 32 for c in name) or not re.search(r"\w", name):
        raise ValueError("Use letters or numbers in the name.")
    return name

def existing_folder(dest, pid):
    """The name of the folder on `dest` that belongs to the PC with this id, or None when it has none there yet."""
    try:
        kids = [e for e in os.scandir(dest) if not e.name.startswith(".")]
    except OSError:
        return None
    for e in kids:
        try:
            if e.is_dir(follow_symlinks=False):
                data = read_json_at(Path(e.path) / "pc-id.json")
                if isinstance(data, dict) and data.get("id") == pid:
                    return e.name
        except OSError:
            continue
    return None

def folder_taken(dest, name):
    """True when a folder for `name` already exists on `dest` and it is not this PC's own."""
    own = existing_folder(dest, state.PC["id"])
    want = _folder_name(name).lower()
    try:                                               # compared without case: Windows drives treat Sales and sales as one folder
        names = {e.name.lower() for e in os.scandir(dest)}
    except OSError:
        return False
    return want in names and (own is None or want != own.lower())

def sync_folder_names(ds=None):
    """Make this PC's folder on each connected drive carry the PC's current name. A drive that is not plugged in, or a
    folder Windows has open, is left as it is and tried again at the start of the next backup: the folder is found by
    the id inside it, so a backup never depends on the name. Another PC's folder is never touched.
    Returns (renamed, pending): the drives that now match, and the drives still using the old folder name."""
    renamed, pending = [], []
    for d in (state.SETTINGS["destinations"] if ds is None else ds):
        if not os.path.isdir(d):
            pending.append(d)
            continue
        cur = existing_folder(d, state.PC["id"])
        if cur is None:
            continue                                   # nothing of this PC there yet: its folder starts with the new name
        want = _folder_name(state.PC["name"])
        picked = next((c for c in (want, f"{want}-{state.PC['id'][:6]}")
                       if c.lower() == cur.lower() or not (Path(d) / c).exists()), None)
        try:
            if picked is None:
                raise OSError("a folder with that name is already on the drive")
            if picked != cur:
                os.rename(Path(d) / cur, Path(d) / picked)
                old_v, new_v = Path(d) / ".versions" / cur, Path(d) / ".versions" / picked
                if old_v.is_dir() and not new_v.exists():
                    os.rename(old_v, new_v)
            idf = Path(d) / picked / "pc-id.json"
            data = read_json_at(idf)
            if isinstance(data, dict) and data.get("name") != state.PC["name"]:
                data["name"] = state.PC["name"]
                write_json_at(idf, data)
            renamed.append(d)
        except OSError as e:
            persistence.log("warn", "settings", f"Could not rename this PC's folder on {d} to {picked or want}: {e}. It keeps working under its old name.")
            pending.append(d)
    state._PCF.clear()
    return renamed, pending

def peer_folder(dest, r, create=False):
    """Folder on `dest` for another PC that this PC backs up over the network (`r` is the file's `remote` record). It is
    that PC's own folder, the same one it uses when it backs itself up, so its files are one backup however it is made."""
    pid = str(r["pc"])
    return folder_for(dest, pid, (network.PEERS.get(pid) or {}).get("name") or r.get("name") or pid[:6], "", create)

def is_legacy_remote(f):
    """Versions 1.3 to 1.5 filed another PC's files under this PC's folder: Remote PCs / name (id) / folder."""
    return bool(f.get("remote")) and len(Path(f["label"]).parts) >= 3 and Path(f["label"]).parts[0] == "Remote PCs"

def folder_of(dest, f, create=False):
    """The PC folder a file is stored in: its own PC's folder, wherever the backup is made from."""
    r = f.get("remote")
    if r and not is_legacy_remote(f):
        return peer_folder(dest, r, create)
    return pc_folder(dest, create)

def target_of(dest, f, gz, create=False):
    p = Path(dest) / folder_of(dest, f, create) / f["label"] / f["rel"]
    return p.with_name(p.name + ".gz") if gz else p

def foreign_folder(dest, f):
    """True when the file belongs to another PC, so this PC is writing into that PC's folder."""
    return bool(f.get("remote")) and not is_legacy_remote(f)

def stamp_folder(dest, f):
    """Record on the drive that this PC backed up another PC's folder: when, and by whom. The first time in a run it
    also marks the folder as written by someone else, which makes that PC look at it when it checks for stored copies."""
    if not foreign_folder(dest, f):
        return
    folder = folder_of(dest, f)
    key = (dest, folder)
    if key in state._TOUCHED:
        return
    state._TOUCHED[key] = True
    idf = Path(dest) / folder / "pc-id.json"
    data = read_json_at(idf)
    if not isinstance(data, dict):
        return
    by = [x for x in data.get("backed_up_by", []) if isinstance(x, str)]
    if state.PC["name"] not in by:
        by.append(state.PC["name"])
    data["backed_up_by"] = by
    data["last_backup"] = datetime.now().isoformat(sep=" ", timespec="seconds")
    try:
        write_json_at(idf, data)
    except OSError:
        pass

def written_by_others(dest):
    """True when another PC has also been writing into this PC's folder on `dest`."""
    try:
        data = read_json_at(Path(dest) / pc_folder(dest) / "pc-id.json")
    except RuntimeError:
        return False
    return bool(isinstance(data, dict) and data.get("backed_up_by"))

def make_catalog(dest):
    """What other PCs stored on `dest`. This PC's own folder counts too once another PC has written into it."""
    return drivecopies.Catalog(dest, pc_folder(dest), jobs.check_cancel, include_own=written_by_others(dest))

def already_stored(dest, f, h):
    """The copy that is already at this file's place on `dest` has exactly this content: it was put there earlier,
    by this PC or by another PC that backed this PC up. Nothing needs writing; the app just records it."""
    p, gz = find_backup(dest, f)
    if p is None:
        return False
    try:
        if (drivecopies._gz_size(str(p)) if gz else p.stat().st_size) != (f["size"] & 0xFFFFFFFF if gz else f["size"]):
            return False
    except OSError:
        return False
    return drivecopies._hash(str(p), gz) == h

def find_backup(dest, f):
    """Return (path, is_gz) of the copy on `dest`, or (None, False)."""
    for gz in (state.SETTINGS["compress"], not state.SETTINGS["compress"]):
        p = target_of(dest, f, gz)
        if p.exists():
            return p, gz
    return None, False

def vdir(dest, f):
    return Path(dest) / ".versions" / folder_of(dest, f) / f["label"] / Path(f["rel"]).parent

def version_files(dest, f):
    vd = vdir(dest, f)
    base = Path(f["rel"]).name
    out = []
    if vd.is_dir():
        for e in vd.iterdir():
            for name in (base, base + ".gz"):
                if e.name.startswith(name + ".") and TS.fullmatch(e.name[len(name) + 1:]):
                    out.append((e, e.name[len(name) + 1:], name != base))
    return sorted(out, key=lambda x: x[1], reverse=True)

def archive_version(dest, f, tgt, keep):
    vd = vdir(dest, f)
    vd.mkdir(parents=True, exist_ok=True)
    when = datetime.fromtimestamp(tgt.stat().st_mtime).replace(microsecond=0)
    dest = vd / f"{tgt.name}.{when:%Y%m%d-%H%M%S}"
    while dest.exists():                                  # two changes in the same second: never replace the older restore point
        when += timedelta(seconds=1)
        dest = vd / f"{tgt.name}.{when:%Y%m%d-%H%M%S}"
    os.replace(tgt, dest)
    mine = sorted((e for e in vd.iterdir()
                   if e.name.startswith(tgt.name + ".") and TS.fullmatch(e.name[len(tgt.name) + 1:])),
                  key=lambda e: e.name, reverse=True)
    for e in mine[keep:]:
        e.unlink(missing_ok=True)

def safe_name(s):
    return re.sub(r'[<>:"/\\|?*]', "_", str(s)).strip(" .") or "PC"

def clean_remote_rel(rel):
    """A file path sent by another PC, checked before it is ever used to build a path on this PC's drive. Returns the
    path or None. A PC that is paired but misbehaving must not be able to write outside its own backup folder."""
    if not isinstance(rel, str) or not rel or len(rel) > 1000 or "\\" in rel or "\x00" in rel:
        return None
    for part in rel.split("/"):
        if (part in ("", ".", "..") or ":" in part or part != part.strip(" ") or part.endswith(".") or any(ord(c) < 32 for c in part)
                or part.split(".")[0].upper() in RESERVED):
            return None
    return rel

def peer_tag(peer):
    """A PC's name plus a short piece of its unique id, so two PCs that share a name can never share a folder or a file id."""
    return f"{safe_name(peer['name'])} ({safe_name(str(peer['id']))[:6]})"

def remote_key(peer, root):
    """How a folder of another PC is shown in the file list: Other PCs / name (id) / folder. A plain relative path, so every
    path function treats it like any other (a share-style \\\\name\\folder is mangled by Windows' own path code)."""
    return os.path.join("Other PCs", peer_tag(peer), safe_name(root))

def remote_label(root):
    """The folder name for a shared folder of another PC inside that PC's own folder on the drive. It follows the same
    rule as a local folder's name, so a folder backed up from either PC lands in the same place."""
    name = safe_name(root)
    return "_" + name if name.upper() in RESERVED else name

def old_remote_key(peer, root):
    """The share-style form versions 1.3.0 and 1.3.1 wrote, kept only to carry their lists over."""
    return os.sep * 2 + peer_tag(peer) + os.sep + safe_name(root)

def remote_keys():
    out = []
    for rs in state.SETTINGS.get("remote_sources", []):
        peer = network.PEERS.get(rs.get("pc", ""))
        if peer:
            out.append(remote_key(peer, rs["root"]))
    return out

def all_sources():
    return list(sources()) + remote_keys()

def pc_key(f):
    """Which PC a file is on: THIS_PC, or the id of the paired PC it was read from."""
    r = f.get("remote")
    return r["pc"] if r else state.THIS_PC

def source_pcs():
    """{source folder: PC key} for every folder that is scanned, this PC's and other PCs'."""
    out = {src: state.THIS_PC for src in sources()}
    for rs in state.SETTINGS.get("remote_sources", []):
        peer = network.PEERS.get(rs.get("pc", ""))
        if peer:
            out[remote_key(peer, rs["root"])] = peer["id"]
    return out

def pc_card(key, remote_name=None):
    """How a PC is shown at the head of its group: its name, whether it is this one, and whether it can be reached now."""
    if key == state.THIS_PC:
        return {"key": state.THIS_PC, "name": state.PC["name"], "this": True, "state": "online", "text": ""}
    peer = network.PEERS.get(key) or {}
    st = network.PEER_STATE.get(key) or {}
    return {"key": key, "name": peer.get("name") or remote_name or "Another PC", "this": False,
            "state": st.get("state", "unknown"), "text": st.get("text", "")}

def rclient(pc_id):
    peer = network.PEERS.get(pc_id)
    if not peer:
        raise RuntimeError("That PC is no longer paired with this one.")
    return remote.RemoteClient(peer, network.AGENT.identity(), network.PEERS)

def src_stat(f):
    r = f.get("remote")
    if r:
        size, mtime = rclient(r["pc"]).stat(r["root"], r["rel"])
        return SimpleNamespace(st_size=size, st_mtime=mtime)
    return os.stat(f["path"])

def src_open(f):
    r = f.get("remote")
    return rclient(r["pc"]).open(r["root"], r["rel"]) if r else open(f["path"], "rb")

def src_hash(f):
    r = f.get("remote")           # the other PC reads its own disk: nothing is sent just to be hashed
    return rclient(r["pc"]).hash(r["root"], r["rel"]) if r else hashing.hash_file(f["path"], cancellable=True)

RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}

MAX_PC_NAME = 40

TS = re.compile(r"\d{8}-\d{6}")
