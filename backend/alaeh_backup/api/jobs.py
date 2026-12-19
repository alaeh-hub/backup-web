"""HTTP handlers for jobs."""
from flask import Blueprint
from alaeh_backup.services import backup as backup_service
from alaeh_backup.services import jobs
from alaeh_backup.services import restore as restore_service
from alaeh_backup.services import scan as scan_service
from alaeh_backup.services import settings
from alaeh_backup import state
from flask import jsonify
from flask import request

bp = Blueprint('jobs', __name__)



@bp.get('/api/job')
def get_job():
    with state.LOCK:
        return jsonify(state.JOB)

@bp.post('/api/job/cancel')
def cancel_job():
    state.CANCEL.set()
    return "", 204

@bp.post('/api/scan')
def scan():
    return jobs.started(jobs.start_job("scan", scan_service.scan_job))

@bp.post('/api/backup')
def backup():
    return jobs.started(jobs.start_job("backup", backup_service.backup_job, "manual", True))

@bp.post('/api/verify')
def verify():
    return jobs.started(jobs.start_job("verify", backup_service.verify_job))

@bp.post('/api/restore')
def restore():
    b = request.get_json(silent=True) or {}
    items = b.get("items") or []
    if not items:
        return jsonify(error="Nothing selected to restore"), 400
    if settings.is_unc(b.get("target") or ""):
        return jsonify(error="Network paths are not allowed. Use a drive letter."), 400
    try:
        as_of = restore_service.parse_as_of(b.get("as_of"))
    except ValueError as e:
        return jsonify(error=str(e)), 400
    return jobs.started(jobs.start_job("restore", restore_service.restore_job, items, (b.get("target") or "").strip(), bool(b.get("overwrite")), as_of))



