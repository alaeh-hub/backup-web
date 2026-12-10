"""Application bootstrap and command-line server entry point."""
import os
import threading

from . import state
from .api import app
from .services.persistence import saver
from .services.scheduler import scheduler

def serve():
    if state.BIND_HOST not in ("127.0.0.1", "localhost", "::1") and not state.PASSWORD:
        raise SystemExit("BACKUP_HOST opens the tool to the network. Set BACKUP_PASSWORD first.")
    threading.Thread(target=saver, daemon=True).start()
    threading.Thread(target=scheduler, daemon=True).start()
    app.run(host=state.BIND_HOST, port=int(os.environ.get("BACKUP_PORT", "5001")), threaded=True)
