"""HTTP handlers for network."""
from flask import Blueprint
from alaeh_backup.services import filesystem
from alaeh_backup.services import network
from alaeh_backup.services import persistence
from alaeh_backup import state
from alaeh_backup.api import errors
from flask import jsonify
from flask import request
import agent as agent_mod
import os
import remote
import socket

bp = Blueprint('network', __name__)



@bp.get('/api/agent')
def agent_status():
    return jsonify(network.AGENT.status())

@bp.post('/api/agent/start')
def agent_start():
    try:
        st = network.AGENT.start(host=os.environ.get("BACKUP_SHARE_HOST") or "0.0.0.0")      # BACKUP_SHARE_HOST: bind to one address only
    except Exception as e:
        return errors.bad(e)
    persistence.log("info", "wireless", f"Sharing turned on (port {st['port']})")
    return jsonify(st)

@bp.post('/api/agent/stop')
def agent_stop():
    st = network.AGENT.stop()
    persistence.log("info", "wireless", "Sharing turned off")
    return jsonify(st)

@bp.post('/api/agent/roots')
def agent_roots():
    try:
        network.AGENT.set_roots((request.get_json(silent=True) or {}).get("roots") or [])
    except (ValueError, TypeError) as e:
        return errors.bad(e)
    return jsonify(network.AGENT.status())

@bp.post('/api/agent/settings')
def agent_settings():
    try:
        network.AGENT.set_auto_off((request.get_json(silent=True) or {}).get("auto_off_hours", 8))
    except (ValueError, TypeError) as e:
        return errors.bad(e)
    return jsonify(network.AGENT.status())

@bp.post('/api/agent/pairing')
def agent_pairing():
    try:
        network.AGENT.new_pairing()
    except RuntimeError as e:
        return errors.bad(e)
    return jsonify(network.AGENT.status())

@bp.post('/api/agent/revoke')
def agent_revoke():
    network.AGENT.revoke(str((request.get_json(silent=True) or {}).get("id") or ""))
    persistence.log("info", "wireless", "A paired PC was removed from this PC's list")
    return jsonify(network.AGENT.status())

@bp.get('/api/peers')
def peers_list():
    if request.args.get("check") == "1":
        network.probe_peers()                                      # is each PC there, and is it sharing?
    return jsonify([network.peer_view(p) for p in network.PEERS.all()])

@bp.post('/api/peers/discover')
def peers_discover():
    paired = {p["id"] for p in network.PEERS.all()}
    return jsonify([{**f, "paired": f["id"] in paired} for f in remote.discover(2.0) if f["id"] != state.PC["id"]])

@bp.post('/api/peers/pair')
def peers_pair():
    b = request.get_json(silent=True) or {}
    host, code = str(b.get("host") or "").strip(), b.get("code")
    try:
        port = int(b.get("port") or agent_mod.BASE_PORT)
        ip = socket.gethostbyname(host)
    except (ValueError, OSError):
        return errors.bad("Cannot find that address. Type the PC's IP address, for example 192.168.1.40.")
    if not agent_mod.is_lan(ip):
        return errors.bad("Only PCs on your own network can be paired.")
    try:
        peer = remote.pair(ip, port, code, state.PC["name"], network.AGENT.identity())
    except remote.RemoteError as e:
        return errors.bad(e, 403)
    except Exception as e:
        return errors.bad(f"Pairing failed ({e.__class__.__name__}).", 502)
    if peer["id"] == state.PC["id"]:
        return errors.bad("That is this PC.")
    known = network.PEERS.get(peer["id"])
    if known and known["fp"] != peer["fp"]:
        return errors.bad("A PC with that id is already paired under a different identity. Forget it first if it was reinstalled.", 409)
    network.PEERS.add(peer)
    persistence.log("info", "wireless", f"Paired with {peer['name']}")
    return jsonify(network.peer_view(peer))

@bp.post('/api/peers/<pid>/forget')
def peers_forget(pid):
    network.PEERS.remove(pid)
    state.SETTINGS["remote_sources"] = [rs for rs in state.SETTINGS.get("remote_sources", []) if rs.get("pc") != pid]
    persistence.write_json("settings.json", state.SETTINGS)
    with state.LOCK:
        persistence.mark()
    persistence.log("info", "wireless", "A PC was forgotten")
    return jsonify(ok=True)

@bp.get('/api/peers/<pid>/roots')
def peers_roots(pid):
    if not network.PEERS.get(pid):
        return errors.bad("Unknown PC", 404)
    try:
        hello = filesystem.rclient(pid).hello()
    except remote.RemoteError as e:
        return errors.bad(network.STATE_TEXT[network.set_peer_state(pid, network.kind_state(e.kind))], 502)
    network.set_peer_state(pid, "online")
    chosen = [rs["root"] for rs in state.SETTINGS.get("remote_sources", []) if rs.get("pc") == pid]
    return jsonify(online=True, name=hello.get("name"), roots=[{"label": r, "chosen": r in chosen} for r in hello.get("roots", [])])

@bp.post('/api/peers/<pid>/sources')
def peers_sources(pid):
    if not network.PEERS.get(pid):
        return errors.bad("Unknown PC", 404)
    roots = [str(r) for r in (request.get_json(silent=True) or {}).get("roots", [])]
    keep = [rs for rs in state.SETTINGS.get("remote_sources", []) if rs.get("pc") != pid]
    state.SETTINGS["remote_sources"] = keep + [{"pc": pid, "root": r} for r in dict.fromkeys(roots)]
    persistence.write_json("settings.json", state.SETTINGS)
    with state.LOCK:
        persistence.mark()
    persistence.log("info", "wireless", f"Folders to back up from {network.PEERS.get(pid)['name']}: {', '.join(roots) or 'none'}")
    return jsonify(network.peer_view(network.PEERS.get(pid)))



