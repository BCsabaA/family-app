"""Application Factory for family-app."""
import os
from flask import Flask, jsonify
from app.config import config_by_name
from app.extensions import csrf, db, login_manager, migrate


def create_app(config_name: str | None = None) -> Flask:
    """Create and configure the Flask application instance."""
    if config_name is None:
        config_name = os.getenv("FLASK_ENV", "default")

    app = Flask(__name__)
    app.config.from_object(config_by_name.get(config_name, config_by_name["default"]))

    # Initialize Flask extensions
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)

    # Temporary user_loader placeholder for v0.1.0 (replaced by User model in v0.2.0)
    @login_manager.user_loader
    def load_user(user_id: str):
        return None

    # System healthcheck endpoint for Docker & monitoring
    @app.route("/health", methods=["GET"])
    def healthcheck():
        return jsonify(
            {
                "status": "ok",
                "app": app.config.get("APP_NAME", "family-app"),
                "version": app.config.get("APP_VERSION", "0.1.0"),
                "environment": config_name,
            }
        ), 200

    return app
