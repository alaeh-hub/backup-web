"""Flask app creation and route registration."""
from flask import Flask
from alaeh_backup import bootstrap, state
from . import security, auth, settings, jobs, file_lists, preview, devices, network, organize, logs, site

def create_app():
    bootstrap.initialize()
    app = Flask(__name__, static_folder=str(state.DIST), static_url_path="")
    app.before_request(security.origin_guard)
    app.before_request(security.guard)
    app.after_request(security.add_headers)
    for module in (auth, settings, jobs, file_lists, preview, devices, network, organize, logs, site):
        app.register_blueprint(module.bp)

    @app.errorhandler(Exception)
    def unexpected(e):
        """An unhandled error: log it, and answer in JSON so the page can show a message instead of crashing on HTML."""
        from flask import jsonify, request
        from werkzeug.exceptions import HTTPException
        if isinstance(e, HTTPException):
            return (jsonify(error=e.description), e.code) if request.path.startswith("/api/") else e
        from alaeh_backup.services import persistence
        persistence.log("error", "api", f"{request.method} {request.path}: {type(e).__name__}: {e}")
        return jsonify(error="Something went wrong. See the log for details."), 500
    return app

app = create_app()
