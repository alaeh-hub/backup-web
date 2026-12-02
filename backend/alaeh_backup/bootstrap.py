"""Load the saved settings, file list and this PC's identity into `state`, once."""
import platform
import uuid

from . import state
from .services import persistence

_done = False


def load_pc():
    pc = persistence.read_json("pc.json", {})
    fresh = not pc.get("id")
    if fresh:
        pc = {"id": uuid.uuid4().hex}
    pc["name"] = pc.get("name") or platform.node() or "PC"
    if "named" not in pc:
        pc["named"] = not fresh
    persistence.write_json("pc.json", pc)
    state.PC.clear()
    state.PC.update(pc)
    return state.PC


def initialize():
    global _done
    if _done:
        return
    state.SETTINGS.update(persistence.read_json("settings.json", {}))
    state.SETTINGS["versions"] = 0
    state.INDEX.update(persistence.read_json("index.json", {}))
    state.GONE.update(persistence.read_json("gone.json", {}))
    state.META.update(persistence.read_json("meta.json", {}))
    state.HISTORY.extend(persistence.read_json("history.json", []))
    load_pc()
    _done = True
