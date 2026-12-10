"""HTTP handlers for logs."""
from flask import Blueprint
from alaeh_backup.services import persistence
from flask import Response
from flask import jsonify
from flask import request
import csv
import io

bp = Blueprint('logs', __name__)



@bp.get('/api/logs')
def logs():
    return jsonify(persistence.read_logs(request.args.get("level", ""), request.args.get("q", "")))

@bp.get('/api/logs.csv')
def logs_csv():
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["time", "level", "action", "message"])
    for r in reversed(persistence.read_logs(request.args.get("level", ""), request.args.get("q", ""), 5000)):
        w.writerow([r["at"], r["level"], r["action"], r["message"]])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=backup-log.csv"})



