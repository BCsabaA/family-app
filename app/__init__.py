"""Flask application factory."""
import os
from flask import Flask, flash, jsonify, redirect, render_template, request, url_for
from sqlalchemy.exc import IntegrityError, OperationalError
from app.config import config_by_name
from app.extensions import csrf, db, login_manager, migrate
from app.models.user import User


def create_app(config_name: str | None = None) -> Flask:
    """Create and configure the Flask application instance."""
    if config_name is None:
        config_name = os.getenv("FLASK_ENV", "development")

    app = Flask(__name__)
    app.config.from_object(config_by_name[config_name])

    # Initialize Flask extensions
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    @app.teardown_request
    def _cleanup_db_session(exception=None):
        """Rollback uncommitted transactions on exception without prematurely removing the session."""
        if exception is not None:
            try:
                db.session.rollback()
            except Exception:
                pass

    # Import models so SQLAlchemy is aware of them
    from app import models  # noqa: F401

    # Register blueprints
    from app.blueprints.auth import auth_bp
    from app.blueprints.desktop import desktop_bp
    from app.blueprints.admin import admin_bp
    from app.blueprints.docs import docs_bp
    from app.blueprints.inventory import inventory_bp
    from app.blueprints.tasks import tasks_bp
    from app.blueprints.shopping import shopping_bp
    from app.blueprints.finance import finance_bp
    from app.blueprints.notes import notes_bp
    from app.blueprints.master_data import master_data_bp

    app.register_blueprint(master_data_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(desktop_bp)
    app.register_blueprint(admin_bp, url_prefix="/admin")
    app.register_blueprint(docs_bp, url_prefix="/docs")
    app.register_blueprint(inventory_bp, url_prefix="/inventory")
    app.register_blueprint(tasks_bp, url_prefix="/tasks")
    app.register_blueprint(shopping_bp, url_prefix="/shopping")
    app.register_blueprint(finance_bp, url_prefix="/finance")
    app.register_blueprint(notes_bp)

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

    # Register custom CLI commands
    from app.cli import register_cli

    register_cli(app)

    # Lightweight container healthcheck endpoint
    @app.route("/health")
    def healthcheck():
        return jsonify(
            {
                "status": "ok",
                "app": app.config["APP_NAME"],
                "version": app.config["APP_VERSION"],
                "environment": app.config.get("ENV", "testing"),
            }
        ), 200

    # Custom error handlers
    @app.errorhandler(403)
    def forbidden_error(error):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found_error(error):
        return render_template("errors/404.html"), 404

    @app.errorhandler(IntegrityError)
    def handle_integrity_error(error):
        db.session.rollback()
        flash("Database constraint error (e.g. an item or record with this name/code already exists).", "danger")
        return redirect(request.referrer or url_for("desktop.index"))

    @app.errorhandler(OperationalError)
    def handle_operational_error(error):
        db.session.rollback()
        db.engine.dispose()
        flash("Temporary database connection hiccup. Please try again.", "warning")
        return redirect(request.referrer or url_for("desktop.index"))

    return app

