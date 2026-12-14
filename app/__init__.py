"""Flask application factory."""
import os
from flask import Flask, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_wtf.csrf import CSRFError
from flask_babel import get_locale, gettext as _, refresh as babel_refresh
from sqlalchemy.exc import IntegrityError, OperationalError
from werkzeug.middleware.proxy_fix import ProxyFix
from app.config import DEFAULT_INSECURE_SECRET_KEY, config_by_name
from app.extensions import babel, csrf, db, login_manager, migrate
from app.models.user import User


def create_app(config_name: str | None = None) -> Flask:
    """Create and configure the Flask application instance."""
    if config_name is None:
        config_name = os.getenv("FLASK_ENV", "development")

    app = Flask(__name__)
    app.config.from_object(config_by_name[config_name])
    if config_name == "production":
        secret = (app.config.get("SECRET_KEY") or "").strip()
        if not secret or secret == DEFAULT_INSECURE_SECRET_KEY:
            raise RuntimeError(
                "Refusing to start in production with the default insecure SECRET_KEY. "
                "Generate a strong random key and set SECRET_KEY in your .env file."
            )

    if app.config.get("TRUST_PROXY"):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    # Initialize Flask extensions
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)

    def _select_locale() -> str:
        from flask_login import current_user

        supported = current_app.config.get("BABEL_SUPPORTED_LOCALES", ["en", "hu"])
        if current_user.is_authenticated:
            user_lang = getattr(current_user, "language", None)
            if user_lang in supported:
                return user_lang
        return current_app.config.get("BABEL_DEFAULT_LOCALE", "en")

    babel.init_app(app, locale_selector=_select_locale)

    @app.before_request
    def _reset_babel_locale_cache():
        babel_refresh()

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
    from app.blueprints.attachments import attachments_bp
    from app.blueprints.documents import documents_bp
    from app.blueprints.calendar import calendar_bp
    from app.blueprints.weather import weather_bp

    app.register_blueprint(weather_bp)
    app.register_blueprint(calendar_bp)
    app.register_blueprint(master_data_bp)
    app.register_blueprint(attachments_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(desktop_bp)
    app.register_blueprint(admin_bp, url_prefix="/admin")
    app.register_blueprint(docs_bp, url_prefix="/docs")
    app.register_blueprint(inventory_bp, url_prefix="/inventory")
    app.register_blueprint(tasks_bp, url_prefix="/tasks")
    app.register_blueprint(shopping_bp, url_prefix="/shopping")
    app.register_blueprint(finance_bp, url_prefix="/finance")
    app.register_blueprint(notes_bp)
    app.register_blueprint(documents_bp)

    # Register global Jinja helpers for macro-accessible attachment & thumbnail lookups
    def _get_attachments_for(entity_type: str, entity_id: int):
        from app.models.attachment import Attachment

        return db.session.scalars(
            db.select(Attachment)
            .filter_by(entity_type=entity_type, entity_id=entity_id)
            .order_by(Attachment.created_at.desc(), Attachment.id.desc())
        ).all()

    def _get_primary_image_for(entity_type: str, entity_id: int):
        for att in _get_attachments_for(entity_type, entity_id):
            if att.is_image:
                return att
        return None

    app.jinja_env.globals["get_attachments_for"] = _get_attachments_for
    app.jinja_env.globals["get_primary_image_for"] = _get_primary_image_for


    # Inject accessible apps and active app sublinks into all templates for the global bottom taskbar
    @app.context_processor
    def inject_taskbar_apps():
        from flask_login import current_user
        from app.models.application import Application
        from app.models.permission import ACCESS_NONE, Permission
        from app.blueprints.desktop.routes import AVAILABLE_THEMES, LIGHT_THEMES, POPULAR_ICONS

        if not current_user.is_authenticated:
            return {
                "taskbar_apps": [],
                "active_app_nav": None,
                "available_themes": {},
                "light_themes": LIGHT_THEMES,
                "popular_icons": [],
                "current_locale": str(get_locale()),
            }

        if getattr(current_user, "is_admin", False):
            accessible = db.session.scalars(
                db.select(Application)
                .filter_by(is_active=True)
                .order_by(Application.default_sort_order.asc(), Application.name.asc())
            ).all()
        else:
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

        path = request.path or "/"
        active_app_nav = None
        app_submenus = {
            "/finance": {
                "name": _("Family Finance"),
                "icon": "bi-wallet2",
                "color": "#198754",
                "links": [
                    (_("Budgets & Wallets"), url_for("finance.index"), "bi-wallet2"),
                    (_("Transactions & Splits"), url_for("finance.transactions_list"), "bi-receipt"),
                    (_("Analytics & Charts"), url_for("finance.analytics"), "bi-bar-chart-line-fill"),
                ],
            },
            "/inventory": {
                "name": _("Home Inventory"),
                "icon": "bi-box-seam-fill",
                "color": "#fd7e14",
                "links": [
                    (_("Master Data"), url_for("inventory.index"), "bi-box-seam"),
                    (_("Stock Dashboard"), url_for("inventory.stock_dashboard"), "bi-stack"),
                    (_("Bin Stocktake"), url_for("inventory.stocktake_workspace"), "bi-clipboard2-check"),
                    (_("Transaction History"), url_for("inventory.transaction_history"), "bi-clock-history"),
                ],
            },
            "/shopping": {
                "name": _("Shopping & Prices"),
                "icon": "bi-cart4",
                "color": "#ffc107",
                "links": [
                    (_("Shopping Lists (In-Store)"), url_for("shopping.lists_workspace"), "bi-cart-check"),
                    (_("Online Orders"), url_for("shopping.online_orders"), "bi-truck"),
                    (_("Stores & Aisle Routing"), url_for("shopping.index"), "bi-shop"),
                    (_("Unified Item Catalog"), url_for("shopping.catalog"), "bi-collection"),
                ],
            },
            "/tasks": {
                "name": _("Projects & Tasks"),
                "icon": "bi-kanban-fill",
                "color": "#20c997",
                "links": [
                    (_("Kanban Board"), url_for("tasks.kanban_board"), "bi-kanban"),
                    (_("Task Workspace"), url_for("tasks.task_list"), "bi-list-check"),
                    (_("Projects & Tags"), url_for("tasks.index"), "bi-folder2-open"),
                ],
            },
            "/notes": {
                "name": _("Family Notes"),
                "icon": "bi-journal-richtext",
                "color": "#ffc107",
                "links": [
                    (_("All Notes"), url_for("notes.index"), "bi-journal-text"),
                ],
            },
            "/master-data": {
                "name": _("Master Data Hub"),
                "icon": "bi-database-fill-gear",
                "color": "#0dcaf0",
                "links": [
                    (_("Master Data Hub"), url_for("master_data.index"), "bi-grid-1x2-fill"),
                    (_("Payees / Partners"), url_for("master_data.payees_list"), "bi-person-badge"),
                    (_("Wallets / Pockets"), url_for("master_data.wallets_list"), "bi-wallet2"),
                    (_("Finance Categories"), url_for("master_data.finance_categories_list"), "bi-tags-fill"),
                    (_("Catalog Items"), url_for("master_data.items_list"), "bi-box-seam"),
                    (_("Inventory Categories"), url_for("master_data.inventory_categories_list"), "bi-collection"),
                    (_("Storage Locations"), url_for("master_data.locations_list"), "bi-house-door"),
                    (_("Storage Bins"), url_for("master_data.bins_list"), "bi-inboxes"),
                    (_("Units of Measure"), url_for("master_data.units_list"), "bi-rulers"),
                    (_("Stores"), url_for("master_data.stores_list"), "bi-shop"),
                    (_("Countries"), url_for("master_data.countries_list"), "bi-flag"),
                    (_("Currencies"), url_for("master_data.currencies_list"), "bi-currency-exchange"),
                    (_("Projects"), url_for("master_data.projects_list"), "bi-kanban"),
                    (_("Global Tags"), url_for("master_data.tags_list"), "bi-tags"),
                    (_("Document Types"), url_for("master_data.document_types_list"), "bi-file-earmark-lock2"),
                    (_("Calendar Categories"), url_for("master_data.calendar_categories_list"), "bi-calendar3"),
                ],
            },
            "/admin": {
                "name": _("Admin & Settings"),
                "icon": "bi-sliders",
                "color": "#0d6efd",
                "links": [
                    (_("Users & RBAC Matrix"), url_for("admin.index"), "bi-people-fill"),
                    (_("Bank Import (CSV / XLSX)"), url_for("admin.bank_imports"), "bi-file-earmark-spreadsheet-fill"),
                    (_("Backup & Restore"), url_for("admin.backups"), "bi-archive-fill"),
                ],
            },
            "/docs": {
                "name": _("Documentation"),
                "icon": "bi-book-half",
                "color": "#198754",
                "links": [
                    (_("Documentation Hub"), url_for("docs.index"), "bi-journal-code"),
                ],
            },
            "/documents": {
                "name": _("Documents Vault"),
                "icon": "bi-file-earmark-lock2-fill",
                "color": "#6f42c1",
                "links": [
                    (_("All Documents"), url_for("documents.index"), "bi-file-earmark-lock2"),
                ],
            },
            "/calendar": {
                "name": _("Family Calendar"),
                "icon": "bi-calendar3",
                "color": "#0ea5e9",
                "links": [
                    (_("Monthly View"), url_for("calendar.index", view="month"), "bi-calendar3"),
                    (_("Agenda (30 Days)"), url_for("calendar.index", view="agenda"), "bi-list-ul"),
                ],
            },
        }

        for prefix, nav_data in app_submenus.items():
            if path == prefix or path.startswith(prefix + "/"):
                active_app_nav = nav_data
                break

        return {
            "taskbar_apps": accessible,
            "active_app_nav": active_app_nav,
            "available_themes": AVAILABLE_THEMES,
            "light_themes": LIGHT_THEMES,
            "popular_icons": POPULAR_ICONS,
            "current_locale": str(get_locale()),
        }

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
                "environment": app.config.get("APP_ENV", config_name),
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
        flash(_("Database constraint error (e.g. an item or record with this name/code already exists)."), "danger")
        return redirect(request.referrer or url_for("desktop.index"))

    @app.errorhandler(OperationalError)
    def handle_operational_error(error):
        db.session.rollback()
        db.engine.dispose()
        flash(_("Temporary database connection hiccup. Please try again."), "warning")
        return redirect(request.referrer or url_for("desktop.index"))

    @app.errorhandler(CSRFError)
    def handle_csrf_error(_exc):
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify(
                {
                    "status": "error",
                    "code": "csrf_expired",
                    "error": str(
                        _("Your session security token has expired. Please refresh the page and try again.")
                    ),
                }
            ), 400
        flash(_("Your session security token expired. Please refresh or resubmit the form."), "warning")
        target = (
            request.referrer
            if (request.referrer and request.host in request.referrer)
            else url_for("desktop.index")
        )
        return redirect(target)
    
    return app