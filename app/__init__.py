"""Application Factory for family-app (v1.0.0 Core Platform)."""
import os
from flask import Flask, jsonify, render_template
from app.cli import register_cli
from app.config import config_by_name
from app.extensions import csrf, db, login_manager, migrate
from app.models.user import User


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

    @login_manager.user_loader
    def load_user(user_id: str) -> User | None:
        return db.session.get(User, int(user_id))

    # Register CLI commands
    register_cli(app)

    # Register Blueprints
    from app.blueprints.admin import admin_bp
    from app.blueprints.auth import auth_bp
    from app.blueprints.desktop import desktop_bp
    from app.blueprints.docs import docs_bp
    from app.blueprints.finance import finance_bp
    from app.blueprints.inventory import inventory_bp
    from app.blueprints.shopping import shopping_bp
    from app.blueprints.tasks import tasks_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(desktop_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(docs_bp)
    app.register_blueprint(finance_bp)
    app.register_blueprint(inventory_bp)
    app.register_blueprint(shopping_bp)
    app.register_blueprint(tasks_bp)

    # Inject accessible apps into all templates for the global bottom taskbar
    @app.context_processor
    def inject_taskbar_apps():
        from flask_login import current_user
        from app.models.application import Application
        from app.models.permission import ACCESS_NONE, Permission

        if not current_user.is_authenticated:
            return {"taskbar_apps": []}

        if getattr(current_user, "is_admin", False):
            apps = db.session.scalars(
                db.select(Application)
                .filter_by(is_active=True)
                .order_by(Application.default_sort_order.asc(), Application.name.asc())
            ).all()
            return {"taskbar_apps": apps}

        # Filter by user permissions
        user_perms = {
            p.app_id: p.access_level
            for p in db.session.scalars(
                db.select(Permission).filter_by(user_id=current_user.id)
            ).all()
        }
        all_apps = db.session.scalars(
            db.select(Application)
            .filter_by(is_active=True)
            .order_by(Application.default_sort_order.asc(), Application.name.asc())
        ).all()
        accessible = [
            a for a in all_apps
            if user_perms.get(a.id, ACCESS_NONE) != ACCESS_NONE
        ]
        return {"taskbar_apps": accessible}

    # Custom Web OS error handlers
    @app.errorhandler(403)
    def forbidden_error(error):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found_error(error):
        return render_template("errors/404.html"), 404

    # System healthcheck endpoint for Docker & monitoring
    @app.route("/health", methods=["GET"])
    def healthcheck():
        return jsonify(
            {
                "status": "ok",
                "app": app.config.get("APP_NAME", "family-app"),
                "version": app.config.get("APP_VERSION", "1.0.0"),
                "environment": config_name,
            }
        ), 200

    return app
