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

TOKEN_TTL = 12 * 3600       # a sign-in lasts half a day
MAX_TOKENS = 50             # oldest sign-ins are dropped beyond this



def issue_token():
    now = time.time()
    with state.LOCK:
        purge(now)
        t = secrets.token_hex(24)
        state.TOKENS.add(t)
        state.TOKEN_AGE[t] = now
        for old in sorted(state.TOKEN_AGE, key=state.TOKEN_AGE.get)[:max(0, len(state.TOKEN_AGE) - MAX_TOKENS)]:
            state.TOKENS.discard(old)
            state.TOKEN_AGE.pop(old, None)
    return t

def purge(now=None):
    """Forget expired sign-ins and old failed attempts, so neither grows forever."""
    now = now or time.time()
    for t, born in list(state.TOKEN_AGE.items()):
        if now - born > TOKEN_TTL:
            state.TOKENS.discard(t)
            state.TOKEN_AGE.pop(t, None)
    for ip, times in list(state.FAILS.items()):
        recent = [x for x in times if now - x < 60]
        if recent:
            state.FAILS[ip] = recent
        else:
            state.FAILS.pop(ip, None)

def valid_token(t):
    if not t or t not in state.TOKENS:
        return False
    born = state.TOKEN_AGE.get(t)
    if born is not None and time.time() - born > TOKEN_TTL:
        state.TOKENS.discard(t)
        state.TOKEN_AGE.pop(t, None)
        return False
    return True

@bp.get('/api/auth/status')
def auth_status():
    wid = request.args.get("window", "")
    if wid:
        state.WINDOW_PINGS[wid[:40]] = time.time()
    return jsonify(required=bool(state.PASSWORD), authed=(not state.PASSWORD) or valid_token(request.cookies.get("abt")),
                   version=updater.current_version())      # the desktop launcher uses this to tell copies apart

@bp.post('/api/auth/login')
def login():
    pw = (request.get_json(silent=True) or {}).get("password", "")
    ip, now = request.remote_addr or "", time.time()
    purge(now)
    recent = state.FAILS.get(ip, [])
    if len(recent) >= 5:
        return jsonify(error="Too many wrong passwords. Wait a minute."), 429
    if not state.PASSWORD or (isinstance(pw, str) and hmac.compare_digest(pw.encode("utf8"), state.PASSWORD.encode("utf8"))):
        r = jsonify(ok=True)
        r.set_cookie("abt", issue_token(), httponly=True, samesite="Strict", secure=request.is_secure, max_age=TOKEN_TTL)
        return r
    state.FAILS[ip] = recent + [now]
    persistence.log("warn", "auth", "Wrong password attempt")
    return jsonify(error="Wrong password"), 401

@bp.post('/api/auth/logout')
def logout():
    t = request.cookies.get("abt")
    state.TOKENS.discard(t)
    state.TOKEN_AGE.pop(t, None)
    r = jsonify(ok=True)
    r.delete_cookie("abt")
    return r



