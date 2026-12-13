"""Flask CLI commands and initial admin, app, unit, currency, and country bootstrap utilities."""
import json
from pathlib import Path
import click
from flask import Flask, current_app
from sqlalchemy import inspect, text
from sqlalchemy.exc import OperationalError, ProgrammingError
from app.extensions import db
from app.models.application import Application
from app.models.inventory import InventoryUnit
from app.models.shopping import Country, Currency
from app.models.user import User

DEFAULT_CORE_APPS = [
    {
        "slug": "admin",
        "name": "Admin & Settings",
        "description": "Manage users, applications, and access permissions",
        "app_type": "internal",
        "target_url": "/admin",
        "icon_class": "bi-sliders",
        "icon_color": "#0d6efd",
        "default_sort_order": 10,
    },
    {
        "slug": "docs",
        "name": "Documentation",
        "description": "System specification, setup guide, and changelog",
        "app_type": "internal",
        "target_url": "/docs",
        "icon_class": "bi-book-half",
        "icon_color": "#198754",
        "default_sort_order": 20,
    },
    {
        "slug": "inventory",
        "name": "Inventory",
        "description": "Multi-location household stock management",
        "app_type": "internal",
        "target_url": "/inventory",
        "icon_class": "bi-box-seam",
        "icon_color": "#fd7e14",
        "default_sort_order": 30,
    },
    {
        "slug": "tasks",
        "name": "Task Manager",
        "description": "Projects, global tags, and recurring family tasks",
        "app_type": "internal",
        "target_url": "/tasks/board",
        "icon_class": "bi-check2-square",
        "icon_color": "#20c997",
        "default_sort_order": 40,
    },
    {
        "slug": "shopping",
        "name": "Shopping List",
        "description": "Multi-store shopping lists with aisle routing and stock sync",
        "app_type": "internal",
        "target_url": "/shopping",
        "icon_class": "bi-cart-check",
        "icon_color": "#e83e8c",
        "default_sort_order": 50,
    },
    {
        "slug": "finance",
        "name": "Family Finance",
        "description": "Multi-wallet budgeting, split transactions, and expense tracking",
        "app_type": "internal",
        "target_url": "/finance",
        "icon_class": "bi-wallet2",
        "icon_color": "#198754",
        "default_sort_order": 60,
    },
    {
        "slug": "notes",
        "name": "Family Notes",
        "description": "Markdown knowledge base and quick notes with project & tag filtering",
        "app_type": "internal",
        "target_url": "/notes",
        "icon_class": "bi-journal-richtext",
        "icon_color": "#ffc107",
        "default_sort_order": 70,
    },
    {
        "slug": "master_data",
        "name": "Master Data Hub",
        "description": "Centralized maintenance, filtering, and lifecycle control for all master data",
        "app_type": "internal",
        "target_url": "/master-data",
        "icon_class": "bi-database-fill-gear",
        "icon_color": "#0dcaf0",
        "default_sort_order": 80,
    },
    {
        "slug": "documents",
        "name": "Documents Vault",
        "description": "Manage official IDs, contracts, warranties, scans, and helper attachments",
        "app_type": "internal",
        "target_url": "/documents/",
        "icon_class": "bi-file-earmark-lock2-fill",
        "icon_color": "#6f42c1",
        "default_sort_order": 55,
    },
    {
        "slug": "calendar",
        "name": "Family Calendar",
        "description": "Unified family calendar with events, tasks, document expiries, and recurring bills",
        "app_type": "internal",
        "target_url": "/calendar/",
        "icon_class": "bi-calendar3",
        "icon_color": "#0ea5e9",
        "default_sort_order": 45,
    },

]


def ensure_schema_upgrades() -> None:
    """Safely apply non-destructive column additions to existing database tables."""
    try:
        inspector = inspect(db.engine)
        tables = set(inspector.get_table_names())

        if "inv_items" in tables:
            columns = {col["name"] for col in inspector.get_columns("inv_items")}
            if "is_stocked" not in columns:
                db.session.execute(
                    text("ALTER TABLE inv_items ADD COLUMN is_stocked BOOLEAN NOT NULL DEFAULT TRUE")
                )
            if "track_expiration" not in columns:
                db.session.execute(
                    text("ALTER TABLE inv_items ADD COLUMN track_expiration BOOLEAN NOT NULL DEFAULT FALSE")
                )
            db.session.commit()

        if "inv_stocktake_lines" in tables:
            st_cols = {col["name"] for col in inspector.get_columns("inv_stocktake_lines")}
            if "expiration_date" not in st_cols:
                db.session.execute(
                    text("ALTER TABLE inv_stocktake_lines ADD COLUMN expiration_date DATE")
                )
            if "is_opened" not in st_cols:
                db.session.execute(
                    text("ALTER TABLE inv_stocktake_lines ADD COLUMN is_opened BOOLEAN NOT NULL DEFAULT FALSE")
                )
                
            try:
                db.session.execute(
                    text("ALTER TABLE inv_stocktake_lines DROP CONSTRAINT IF EXISTS uq_inv_stocktake_lines_session_item")
                )
            except Exception:
                pass
            db.session.commit()

        if "inv_batches" in tables:
            batch_cols = {col["name"] for col in inspector.get_columns("inv_batches")}
            if "is_opened" not in batch_cols:
                db.session.execute(
                    text("ALTER TABLE inv_batches ADD COLUMN is_opened BOOLEAN NOT NULL DEFAULT FALSE")
                )
            if "opened_at" not in batch_cols:
                db.session.execute(
                    text("ALTER TABLE inv_batches ADD COLUMN opened_at TIMESTAMP")
                )
            db.session.commit()

        if "core_users" in tables:
            user_columns = {col["name"] for col in inspector.get_columns("core_users")}
            if "default_wallet_id" not in user_columns:
                db.session.execute(
                    text("ALTER TABLE core_users ADD COLUMN default_wallet_id INTEGER REFERENCES fin_wallets(id) ON DELETE SET NULL")
                )
            if "default_country_code" not in user_columns:
                db.session.execute(
                    text("ALTER TABLE core_users ADD COLUMN default_country_code VARCHAR(2) DEFAULT 'HU'")
                )
            if "default_currency_code" not in user_columns:
                db.session.execute(
                    text("ALTER TABLE core_users ADD COLUMN default_currency_code VARCHAR(3) DEFAULT 'HUF'")
                )
                # One-time reset of legacy store aisle mappings on upgrade to v8.3.0
                if "shop_store_categories" in tables:
                    db.session.execute(text("DELETE FROM shop_store_categories"))
            if "week_start_day" not in user_columns:
                db.session.execute(
                    text("ALTER TABLE core_users ADD COLUMN week_start_day INTEGER NOT NULL DEFAULT 0")
                )
            if "weather_city" not in user_columns:
                db.session.execute(
                    text("ALTER TABLE core_users ADD COLUMN weather_city VARCHAR(120) DEFAULT 'Budapest'")
                )
            if "weather_lat" not in user_columns:
                db.session.execute(
                    text("ALTER TABLE core_users ADD COLUMN weather_lat DOUBLE PRECISION DEFAULT 47.4979")
                )
            if "weather_lon" not in user_columns:
                db.session.execute(
                    text("ALTER TABLE core_users ADD COLUMN weather_lon DOUBLE PRECISION DEFAULT 19.0402")
                )
            if "language" not in user_columns:
                db.session.execute(
                    text("ALTER TABLE core_users ADD COLUMN language VARCHAR(8) NOT NULL DEFAULT 'en'")
                )
            if "show_desktop_apps" not in user_columns:
                db.session.execute(
                    text("ALTER TABLE core_users ADD COLUMN show_desktop_apps BOOLEAN NOT NULL DEFAULT TRUE")
                )
                

            db.session.commit()
            
        if "task_items" in tables:
            task_columns = {col["name"] for col in inspector.get_columns("task_items")}
            if "document_id" not in task_columns:
                db.session.execute(
                    text("ALTER TABLE task_items ADD COLUMN document_id INTEGER REFERENCES doc_records(id) ON DELETE SET NULL")
                )
            if "is_reviewed" not in task_columns:
                db.session.execute(
                    text("ALTER TABLE task_items ADD COLUMN is_reviewed BOOLEAN NOT NULL DEFAULT FALSE")
                )

            db.session.commit()

        if "shop_list_items" in tables:
            sli_cols = {col["name"] for col in inspector.get_columns("shop_list_items")}
            if "online_order_id" not in sli_cols:
                db.session.execute(
                    text("ALTER TABLE shop_list_items ADD COLUMN online_order_id INTEGER")
                )
            db.session.commit()

        if "fin_payees" in tables:
            payee_cols = {col["name"] for col in inspector.get_columns("fin_payees")}
            if "is_pending_review" not in payee_cols:
                db.session.execute(
                    text("ALTER TABLE fin_payees ADD COLUMN is_pending_review BOOLEAN NOT NULL DEFAULT FALSE")
                )
            db.session.commit()

        if "fin_categories" in tables:
            fcat_cols = {col["name"] for col in inspector.get_columns("fin_categories")}
            if "is_pending_review" not in fcat_cols:
                db.session.execute(
                    text("ALTER TABLE fin_categories ADD COLUMN is_pending_review BOOLEAN NOT NULL DEFAULT FALSE")
                )
            db.session.commit()

        if "fin_transactions" in tables:
            ftxn_cols = {col["name"] for col in inspector.get_columns("fin_transactions")}
            if "import_batch_id" not in ftxn_cols:
                db.session.execute(
                    text("ALTER TABLE fin_transactions ADD COLUMN import_batch_id INTEGER")
                )
            if "reconciled_batch_id" not in ftxn_cols:
                db.session.execute(
                    text("ALTER TABLE fin_transactions ADD COLUMN reconciled_batch_id INTEGER")
                )
            if "reconciled_at" not in ftxn_cols:
                db.session.execute(
                    text("ALTER TABLE fin_transactions ADD COLUMN reconciled_at TIMESTAMP WITH TIME ZONE")
                )
            if "external_ref" not in ftxn_cols:
                db.session.execute(
                    text("ALTER TABLE fin_transactions ADD COLUMN external_ref VARCHAR(128)")
                )
            db.session.commit()

        if "fin_bank_import_profiles" in tables:
            bip_cols = {col["name"] for col in inspector.get_columns("fin_bank_import_profiles")}
            if "match_window_days" not in bip_cols:
                db.session.execute(
                    text("ALTER TABLE fin_bank_import_profiles ADD COLUMN match_window_days INTEGER NOT NULL DEFAULT 4")
                )
            db.session.commit()

        if "fin_bank_import_batches" in tables:
            bib_cols = {col["name"] for col in inspector.get_columns("fin_bank_import_batches")}
            if "rows_reconciled" not in bib_cols:
                db.session.execute(
                    text("ALTER TABLE fin_bank_import_batches ADD COLUMN rows_reconciled INTEGER NOT NULL DEFAULT 0")
                )
            db.session.commit()

        # v7.1.0 Master Data Audit & Lifecycle columns
        master_tables = [
            "fin_categories",
            "fin_wallets",
            "fin_payees",
            "inv_locations",
            "inv_bins",
            "inv_categories",
            "inv_units",
            "inv_items",
            "core_currencies",
            "core_countries",
            "core_stores",
            "task_projects",
            "core_tags",
        ]
        for tbl in master_tables:
            if tbl in tables:
                cols = {col["name"] for col in inspector.get_columns(tbl)}
                if "is_active" not in cols:
                    db.session.execute(
                        text(f"ALTER TABLE {tbl} ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT TRUE")
                    )
                if "created_by_id" not in cols:
                    db.session.execute(
                        text(f"ALTER TABLE {tbl} ADD COLUMN created_by_id INTEGER REFERENCES core_users(id) ON DELETE SET NULL")
                    )
                if "created_at" not in cols:
                    db.session.execute(
                        text(f"ALTER TABLE {tbl} ADD COLUMN created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP")
                    )
        if "core_applications" in tables:
            db.session.execute(
                text("UPDATE core_applications SET target_url = '/tasks/board' WHERE slug = 'tasks' AND target_url = '/tasks'")
            )

        db.session.commit()
    except Exception:
        db.session.rollback()



def ensure_initial_admin() -> User | None:
    """Create the initial admin account if core_users is empty."""
    try:
        user_count = db.session.scalar(db.select(db.func.count(User.id)))
    except (OperationalError, ProgrammingError):
        db.session.rollback()
        return None

    if user_count and user_count > 0:
        return None

    username = current_app.config.get("INITIAL_ADMIN_USER", "admin")
    password = current_app.config.get("INITIAL_ADMIN_PASSWORD", "changeme123")

    admin = User(
        username=username,
        display_name="Administrator",
        is_admin=True,
        is_active=True,
        desktop_theme="default-dark",
    )
    admin.set_password(password)
    db.session.add(admin)
    db.session.commit()
    return admin


def ensure_default_apps() -> list[Application]:
    """Seed built-in core applications if they do not exist yet (idempotent)."""
    created_apps: list[Application] = []
    try:
        for app_data in DEFAULT_CORE_APPS:
            existing = db.session.scalar(
                db.select(Application).filter_by(slug=app_data["slug"])
            )
            if existing is None:
                new_app = Application(**app_data)
                db.session.add(new_app)
                created_apps.append(new_app)
        if created_apps:
            db.session.commit()
            from app.services.document_service import ensure_default_document_types
            ensure_default_document_types()
            from app.services.calendar_service import ensure_default_calendar_categories
            ensure_default_calendar_categories()


    except (OperationalError, ProgrammingError):
        db.session.rollback()
    return created_apps


def ensure_default_units() -> None:
    """Seed default units of measure if they do not exist yet."""
    default_units = [
        {"code": "pcs", "name": "Pieces", "allow_decimals": False},
        {"code": "kg", "name": "Kilograms", "allow_decimals": True},
        {"code": "g", "name": "Grams", "allow_decimals": False},
        {"code": "l", "name": "Liters", "allow_decimals": True},
        {"code": "ml", "name": "Milliliters", "allow_decimals": False},
        {"code": "pack", "name": "Pack", "allow_decimals": False},
        {"code": "box", "name": "Box", "allow_decimals": False},
    ]
    try:
        for u_data in default_units:
            existing = db.session.scalar(
                db.select(InventoryUnit).filter_by(code=u_data["code"])
            )
            if existing is None:
                db.session.add(InventoryUnit(**u_data))
        db.session.commit()
    except Exception:
        db.session.rollback()


def ensure_currencies_and_countries() -> tuple[int, int]:
    """Seed currencies and countries from app/data/*.json files idempotently."""
    data_dir = Path(__file__).resolve().parent / "data"
    currencies_file = data_dir / "currencies.json"
    countries_file = data_dir / "countries.json"

    added_currencies = 0
    added_countries = 0

    try:
        if currencies_file.exists():
            currencies_data = json.loads(currencies_file.read_text(encoding="utf-8"))
            for c_data in currencies_data:
                code = c_data["code"].strip().upper()
                if db.session.get(Currency, code) is None:
                    db.session.add(
                        Currency(
                            code=code,
                            name=c_data["name"].strip(),
                            symbol=c_data["symbol"].strip(),
                            is_active=bool(c_data.get("is_active", True)),
                        )
                    )
                    added_currencies += 1
            db.session.flush()

        if countries_file.exists():
            countries_data = json.loads(countries_file.read_text(encoding="utf-8"))
            for cnt_data in countries_data:
                code = cnt_data["code"].strip().upper()
                if db.session.get(Country, code) is None:
                    db.session.add(
                        Country(
                            code=code,
                            name=cnt_data["name"].strip(),
                            default_currency_code=cnt_data.get("default_currency_code"),
                            flag_emoji=cnt_data.get("flag_emoji"),
                            is_active=bool(cnt_data.get("is_active", True)),
                        )
                    )
                    added_countries += 1

        db.session.commit()
    except Exception:
        db.session.rollback()

    return added_currencies, added_countries


def register_cli(app: Flask) -> None:
    """Register custom Flask CLI commands under `flask admin`."""

    @app.cli.group("admin")
    def admin_cli():
        """Administrative and database bootstrap commands."""

    @admin_cli.command("init-db")
    def init_db_command():
        """Create database tables, apply schema upgrades, and seed initial master data."""
        db.create_all()
        ensure_schema_upgrades()
        added_curr, added_cnt = ensure_currencies_and_countries()
        ensure_default_units()
        created_apps = ensure_default_apps()
        created_admin = ensure_initial_admin()
        if created_admin:
            click.echo(f"Initialized database and created initial admin: '{created_admin.username}'.")
        else:
            click.echo("Database tables verified. Users already exist.")
        if created_apps:
            click.echo(f"Seeded {len(created_apps)} default core application(s).")
        click.echo(
            f"Verified units, currencies (+{added_curr}), and countries (+{added_cnt})."
        )


    @admin_cli.command("create-user")
    @click.option("--username", required=True, help="Unique login username.")
    @click.option("--password", required=True, help="Initial plaintext password.")
    @click.option("--display-name", default=None, help="Full or display name.")
    @click.option("--admin/--no-admin", default=False, help="Grant global admin privileges.")
    def create_user_command(
        username: str,
        password: str,
        display_name: str | None,
        admin: bool,
    ):
        """Create a new user account from the command line."""
        existing = db.session.scalar(db.select(User).filter_by(username=username))
        if existing:
            raise click.ClickException(f"User '{username}' already exists.")

        user = User(
            username=username.strip(),
            display_name=(display_name or username).strip(),
            is_admin=admin,
            is_active=True,
        )
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        role_label = "Admin" if admin else "Standard"
        click.echo(f"Created {role_label} user '{user.username}'.")

    @admin_cli.command("backup-export")
    @click.option("--output", required=True, type=click.Path(dir_okay=False), help="Destination .zip file path.")
    @click.option("--db-only", is_flag=True, default=False, help="Export database CSV tables only (skip files).")
    @click.option("--master-only", is_flag=True, default=False, help="Export master data CSV tables only.")
    @click.option("--include-cache", is_flag=True, default=False, help="Include optional cache tables (weather_cache).")
    def backup_export_command(output: str, db_only: bool, master_only: bool, include_cache: bool):
        """Export a full or selective family-app backup ZIP from the command line (v9.9.0)."""
        from app.services.backup_service import FILE_BUNDLES, TABLE_CATALOG, build_backup_zip

        if master_only:
            tables = [s.name for s in TABLE_CATALOG if s.is_master_data]
            bundles: list[str] = []
        else:
            tables = [s.name for s in TABLE_CATALOG if s.default_selected or include_cache]
            bundles = [] if db_only else [b["key"] for b in FILE_BUNDLES]

        zip_buf, manifest = build_backup_zip(selected_tables=tables, selected_bundles=bundles)
        dest = Path(output)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(zip_buf.getvalue())
        total_rows = sum(t["row_count"] for t in manifest["tables"])
        total_files = sum(b["file_count"] for b in manifest["file_bundles"].values())
        click.echo(
            f"Backup written to '{dest}' ({len(manifest['tables'])} tables, {total_rows} rows, {total_files} files)."
        )
