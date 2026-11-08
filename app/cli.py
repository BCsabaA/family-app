"""Flask CLI commands and initial admin/app bootstrap utilities."""
import click
from flask import Flask, current_app
from sqlalchemy.exc import OperationalError, ProgrammingError
from app.extensions import db
from app.models.application import Application
from app.models.inventory import InventoryUnit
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
        "target_url": "/tasks",
        "icon_class": "bi-check2-square",
        "icon_color": "#20c997",
        "default_sort_order": 40,
    },
]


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
    except (OperationalError, ProgrammingError):
        db.session.rollback()
    return created_apps

def ensure_default_units():
    """Seed default units of measure if the table is empty."""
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
            existing = db.session.scalar(db.select(InventoryUnit).filter_by(code=u_data["code"]))
            if existing is None:
                db.session.add(InventoryUnit(**u_data))
        db.session.commit()
    except (OperationalError, ProgrammingError):
        db.session.rollback()


def register_cli(app: Flask) -> None:
    """Register custom Flask CLI commands under `flask admin`."""

    @app.cli.group("admin")
    def admin_cli():
        """Administrative and database bootstrap commands."""

    @admin_cli.command("init-db")
    def init_db_command():
        """Create database tables and bootstrap initial admin, apps, and units."""
        db.create_all()
        created_admin = ensure_initial_admin()
        created_apps = ensure_default_apps()
        ensure_default_units()
        if created_admin:
            click.echo(f"Initialized database and created initial admin: '{created_admin.username}'.")
        else:
            click.echo("Database tables verified. Users already exist.")
        if created_apps:
            click.echo(f"Seeded {len(created_apps)} default core application(s).")
        click.echo("Verified inventory default units of measure.")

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

