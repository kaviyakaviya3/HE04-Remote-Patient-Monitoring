"""
Flask Application Entry Point for HE-04 Remote Patient Monitoring & Early Warning System.
"""

from flask import Flask, jsonify

import config
from database import get_database_stats, init_db
import monitoring
from routes import register_blueprints


def create_app(test_config: dict | None = None) -> Flask:
    """Application factory creating and configuring the Flask app."""
    app = Flask(__name__)
    app.config["SECRET_KEY"] = config.SECRET_KEY
    app.config["DATABASE_PATH"] = config.DATABASE_PATH

    if test_config:
        app.config.update(test_config)

    init_db(app.config["DATABASE_PATH"])
    register_blueprints(app)

    @app.context_processor
    def inject_global_context():
        summary = monitoring.get_dashboard_summary(
            db_path=app.config["DATABASE_PATH"]
        )
        return {
            "safety_disclaimer": config.SAFETY_DISCLAIMER,
            "nav_summary": summary,
        }

    @app.route("/health")
    def health_check():
        return jsonify(
            {
                "status": "ok",
                "project": "HE-04 Remote Patient Monitoring & Early Warning System",
                "phase": 2,
                "dashboard_phase": 4,
                "db_stats": get_database_stats(app.config["DATABASE_PATH"]),
                "safety_notice": config.SAFETY_DISCLAIMER,
            }
        )

    return app


app = create_app()

if __name__ == "__main__":
    app.run(
        host=config.HOST,
        port=config.PORT,
        debug=config.DEBUG
    )
