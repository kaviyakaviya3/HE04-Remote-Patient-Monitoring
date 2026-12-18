"""Flask route blueprints package for HE-04 Remote Patient Monitoring."""

from flask import Flask

from routes.api import api_bp
from routes.dashboard import dashboard_bp
from routes.exports import exports_bp
from routes.patients import patients_bp


def register_blueprints(app: Flask) -> None:
    """Register all application blueprints onto the Flask instance."""
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(patients_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(exports_bp)


__all__ = [
    "api_bp",
    "dashboard_bp",
    "exports_bp",
    "patients_bp",
    "register_blueprints",
]
