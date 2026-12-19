"""HTTP handlers for organize."""
from flask import Blueprint
from alaeh_backup.services import jobs
from alaeh_backup.services import organize as organize_service
from alaeh_backup.services import settings
from flask import jsonify
from flask import request

bp = Blueprint('organize', __name__)



@bp.get('/api/organize/info')
def organize_info():
    return jsonify(target=organize_service.default_org_target(), personal=organize_service.organize_roots("personal"), pc=organize_service.drive_roots())

@bp.post('/api/organize')
def organize():
    b = request.get_json(silent=True) or {}
    if settings.is_unc(b.get("target") or ""):
        return jsonify(error="Network paths are not allowed. Use a drive letter."), 400
    return jobs.started(jobs.start_job("organize", organize_service.organize_job, b.get("scope", "personal"), b.get("target") or organize_service.default_org_target()))



