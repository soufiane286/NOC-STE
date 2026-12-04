import os

from flask import Flask, jsonify, send_from_directory
from flask_cors import CORS

from .config import Config
from .errors import register_error_handlers
from .extensions import db, migrate


def create_app(config_object=Config, **overrides):
    app = Flask(__name__, static_folder=None)
    app.config.from_object(config_object)
    app.config.update(overrides)
    app.json.sort_keys = False

    db.init_app(app)
    migrate.init_app(app, db)
    if app.config.get("CORS_ORIGINS"):
        CORS(app, origins=app.config["CORS_ORIGINS"])

    from . import models  # noqa: F401  (register models for migrations)
    from .api import (
        auth, catalog, clients, dashboard, equipment, imports, ipam, network, notifications, operations, reports,
        reservations, sites, topology, users, vlans, bulk, system,
    )

    for mod in (auth, users, sites, catalog, equipment, dashboard, network, ipam, vlans, clients, reservations,
                notifications, topology, operations, reports, imports, bulk, system):
        app.register_blueprint(mod.bp)

    from .mcp import bp as mcp_bp

    app.register_blueprint(mcp_bp)
    register_error_handlers(app)

    from .cli import register_cli

    register_cli(app)

    # Serve the built web interface from the same process (single-container deployment).
    static_dir = app.config.get("STATIC_DIR")
    if static_dir and os.path.isfile(os.path.join(static_dir, "index.html")):
        @app.get("/", defaults={"path": ""})
        @app.get("/<path:path>")
        def spa(path):
            if path.startswith("api/"):
                return jsonify({"error": {"code": "not_found", "message": "Unknown API endpoint."}}), 404
            full = os.path.join(static_dir, path)
            if path and os.path.isfile(full):
                resp = send_from_directory(static_dir, path)
                if path.startswith("assets/"):
                    resp.headers["Cache-Control"] = "public, max-age=2592000, immutable"
                return resp
            resp = send_from_directory(static_dir, "index.html")
            resp.headers["Cache-Control"] = "no-cache"
            return resp

    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        if resp.mimetype == "application/json":
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    return app
