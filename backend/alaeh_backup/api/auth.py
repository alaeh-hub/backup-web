"""HTTP handlers for auth."""
from flask import Blueprint
from alaeh_backup.services import persistence
from alaeh_backup import state
from flask import jsonify
from flask import request
import hmac
import secrets
import time
import updater

bp = Blueprint('auth', __name__)



@bp.get('/api/auth/status')
def auth_status():
    wid = request.args.get("window", "")
    if wid:
        state.WINDOW_PINGS[wid[:40]] = time.time()
    return jsonify(required=bool(state.PASSWORD), authed=(not state.PASSWORD) or request.cookies.get("abt") in state.TOKENS,
                   version=updater.current_version())      # the desktop launcher uses this to tell copies apart

@bp.post('/api/auth/login')
def login():
    pw = (request.get_json(silent=True) or {}).get("password", "")
    ip, now = request.remote_addr or "", time.time()
    recent = [t for t in state.FAILS.get(ip, []) if now - t < 60]
    if len(recent) >= 5:
        return jsonify(error="Too many wrong passwords. Wait a minute."), 429
    if not state.PASSWORD or (isinstance(pw, str) and hmac.compare_digest(pw.encode("utf8"), state.PASSWORD.encode("utf8"))):
        t = secrets.token_hex(24)
        state.TOKENS.add(t)
        r = jsonify(ok=True)
        r.set_cookie("abt", t, httponly=True, samesite="Strict")
        return r
    state.FAILS[ip] = recent + [now]
    persistence.log("warn", "auth", "Wrong password attempt")
    return jsonify(error="Wrong password"), 401

@bp.post('/api/auth/logout')
def logout():
    state.TOKENS.discard(request.cookies.get("abt"))
    r = jsonify(ok=True)
    r.delete_cookie("abt")
    return r



