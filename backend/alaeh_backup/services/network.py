"""Network services."""
from alaeh_backup import state
import remote
import threading
import time
from . import rules
import agent as agent_mod

def kind_state(kind):
    return {"refused": "off", "unreachable": "offline", "rejected": "removed", "identity": "changed"}.get(kind, "error")

def set_peer_state(pid, state):
    PEER_STATE[pid] = {"state": state, "text": STATE_TEXT[state], "at": time.time()}
    return state

def probe_peers(ids=None, timeout=3):
    """Ask each paired PC (in parallel) whether it is there and sharing. Fast: a few seconds at most."""
    peers = [p for p in PEERS.all() if ids is None or p["id"] in ids]

    def one(p):
        try:
            remote.RemoteClient(p, AGENT.identity(), PEERS, timeout=timeout).hello()
            set_peer_state(p["id"], "online")
        except remote.RemoteError as e:
            set_peer_state(p["id"], kind_state(e.kind))
        except Exception:
            set_peer_state(p["id"], "error")
    threads = [threading.Thread(target=one, args=(p,), daemon=True) for p in peers]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout * 3 + 3)

def offline_pcs(files):
    """Paired PCs whose files are only known from an earlier scan, because they cannot be reached now."""
    out = {}
    for f in files:
        if f.get("stale") and f.get("remote"):
            pid = f["remote"]["pc"]
            peer = PEERS.get(pid)
            if peer:
                st = PEER_STATE.get(pid) or {"state": "offline", "text": STATE_TEXT["offline"]}
                e = out.setdefault(pid, {"id": pid, "name": peer["name"], "state": st["state"], "text": st["text"], "files": 0, "bytes": 0})
                e["files"] += 1
                e["bytes"] += f["size"]
    return list(out.values())

def peer_view(p):
    chosen = [rs["root"] for rs in state.SETTINGS.get("remote_sources", []) if rs.get("pc") == p["id"]]
    st = PEER_STATE.get(p["id"]) or {"state": "unknown", "text": STATE_TEXT["unknown"], "at": None}
    scans = {k.split("/", 1)[1]: v for k, v in state.META.get("remote_scans", {}).items() if k.startswith(p["id"] + "/")}
    return {"id": p["id"], "name": p["name"], "host": p["host"], "port": p["port"], "fingerprint": p["fp"][:16],
            "added": p.get("added", ""), "last_seen": p.get("last_seen", ""), "roots": chosen,
            "state": st["state"], "state_text": st["text"], "checked_at": st["at"], "scans": scans}

AGENT = agent_mod.Agent(lambda: state.DATA / "agent", lambda: state.PC["name"], lambda: state.PC["id"], rules.compile_rules)     # this PC as a shared PC (off by default)

PEERS = remote.PeerStore(lambda: state.DATA / "agent" / "peers.json")                                          # the PCs this PC can back up

STATE_TEXT = {
    "online": "Online.",
    "off": "Sharing is off, or the app is closed, on that PC.",
    "offline": "That PC cannot be reached: it is off, asleep or on another network.",
    "removed": "That PC no longer accepts this PC. Pair again.",
    "changed": "That PC's identity changed. Forget it and pair again.",
    "error": "That PC could not be checked.",
    "unknown": "Not checked yet.",
}

PEER_STATE = {}                                            # pc id -> {"state", "text", "at"}
