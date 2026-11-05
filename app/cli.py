"""Flask CLI commands and initial admin bootstrap utilities."""
import click
from flask import Flask, current_app
from sqlalchemy.exc import OperationalError, ProgrammingError
from app.extensions import db
from app.models.user import User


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


def register_cli(app: Flask) -> None:
    """Register custom Flask CLI commands under `flask admin`."""

    @app.cli.group("admin")
    def admin_cli():
        """Administrative and database bootstrap commands."""

    @admin_cli.command("init-db")
    def init_db_command():
        """Create database tables and bootstrap the initial admin user."""
        db.create_all()
        created = ensure_initial_admin()
        if created:
            click.echo(f"Initialized database and created initial admin: '{created.username}'.")
        else:
            click.echo("Database tables verified. Users already exist.")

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
