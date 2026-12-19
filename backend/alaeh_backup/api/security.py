"""Request origin and login guards for the local Flask API."""
from alaeh_backup import state
from flask import jsonify
from flask import request
from urllib.parse import urlsplit

def origin_guard():
    """Only this PC's own pages may use the API: stops other web sites (DNS rebinding, cross-site forms)."""
    if state.ON_VERCEL and not state.PASSWORD and request.path.startswith("/api/"):
        return jsonify(error="This deployment only serves the download page. Run the app on your own PC."), 403
    if state.BIND_HOST not in ("0.0.0.0", "::") and not state.ON_VERCEL:
        host = (urlsplit("//" + (request.host or "")).hostname or "").lower()
        if host not in state.LOOPBACK_HOSTS and host != state.BIND_HOST.lower():
            return jsonify(error="Blocked: unknown host"), 403
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("Origin")
        if origin:
            o = urlsplit(origin)
            host_port = urlsplit("//" + (request.host or "")).port
            # the page itself, or this tool's own dev page on the same PC (Vite forwards /api with its own Origin)
            ok = o.netloc.lower() == (request.host or "").lower() or (
                (o.hostname or "").lower() in state.LOOPBACK_HOSTS and o.port in (host_port, state.FRONTEND_PORT))
            if not ok:
                return jsonify(error="Blocked: the request came from another site"), 403

def guard():
    if state.PASSWORD and request.path.startswith("/api/") and request.path not in ("/api/auth/status", "/api/auth/login"):
        from alaeh_backup.api.auth import valid_token
        if not valid_token(request.cookies.get("abt")):
            return jsonify(error="Login required"), 401




def add_headers(resp):
    """Headers that stop the pages from being framed, sniffed or sent to other sites, and keep API answers out of caches."""
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    if request.path.startswith("/api/"):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp
