"""HTTP handlers for site."""
from flask import Blueprint
from alaeh_backup import state
from flask import send_from_directory

bp = Blueprint('site', __name__)



@bp.get('/')
def home():
    if (state.DIST / "index.html").exists():
        return send_from_directory(state.DIST, "index.html")
    return "Frontend not built. Run: cd frontend && npm install && npm run build", 404



