"""Flask app creation and route registration."""
from flask import Flask
from alaeh_backup import bootstrap, state
from . import security, auth, settings, jobs, file_lists, preview, devices, network, organize, logs, site

def create_app():
    bootstrap.initialize()
    app = Flask(__name__, static_folder=str(state.DIST), static_url_path="")
    app.before_request(security.origin_guard)
    app.before_request(security.guard)
    for module in (auth, settings, jobs, file_lists, preview, devices, network, organize, logs, site):
        app.register_blueprint(module.bp)
    return app

app = create_app()
