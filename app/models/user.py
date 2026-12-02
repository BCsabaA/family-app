"""User model definition (core_users)."""
from datetime import datetime, timezone
from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash
from app.extensions import db


class User(UserMixin, db.Model):
    """Represents a user account in the family-app platform."""

    __tablename__ = "core_users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False, index=True)
    display_name = db.Column(db.String(120), nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    is_admin = db.Column(db.Boolean, default=False, nullable=False)
    active = db.Column("is_active", db.Boolean, default=True, nullable=False)
    desktop_theme = db.Column(db.String(32), default="default-dark", nullable=False)

    # User Preferences & Quick Capture Defaults (v5.9.0)
    default_wallet_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_wallets.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    default_project_id = db.Column(
        db.Integer,
        db.ForeignKey("task_projects.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    default_shopping_list_id = db.Column(
        db.Integer,
        db.ForeignKey("shop_lists.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    default_bin_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_bins.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    default_payee_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_payees.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    default_category_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_categories.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    default_country_code = db.Column(
        db.String(2),
        db.ForeignKey("core_countries.code", ondelete="SET NULL", use_alter=True),
        nullable=True,
        default="HU",
    )
    default_currency_code = db.Column(
        db.String(3),
        db.ForeignKey("core_currencies.code", ondelete="SET NULL", use_alter=True),
        nullable=True,
        default="HUF",
    )
    week_start_day = db.Column(db.Integer, default=0, nullable=False)  # 0=Monday, 6=Sunday
    weather_city = db.Column(db.String(120), nullable=True, default="Budapest")
    weather_lat = db.Column(db.Float, nullable=True, default=47.4979)
    weather_lon = db.Column(db.Float, nullable=True, default=19.0402)
    language = db.Column(db.String(8), nullable=False, default="en")


    quick_task_pending = db.Column(db.Boolean, default=False, nullable=False)
    quick_transaction_pending = db.Column(db.Boolean, default=True, nullable=False)
    quick_receive_pending = db.Column(db.Boolean, default=True, nullable=False)
    show_desktop_apps = db.Column(db.Boolean, default=True, nullable=False)

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    default_wallet = db.relationship("Wallet", foreign_keys=[default_wallet_id])
    default_project = db.relationship("TaskProject", foreign_keys=[default_project_id])
    default_shopping_list = db.relationship("ShoppingList", foreign_keys=[default_shopping_list_id])
    default_bin = db.relationship("InventoryBin", foreign_keys=[default_bin_id])
    default_payee = db.relationship("Payee", foreign_keys=[default_payee_id])
    default_category = db.relationship("FinanceCategory", foreign_keys=[default_category_id])

    @property
    def is_active(self) -> bool:
        """Return whether the user account is active (overrides Flask-Login UserMixin)."""
        return bool(self.active)

    @is_active.setter
    def is_active(self, value: bool) -> None:
        """Allow setting is_active directly while storing in the underlying active column."""
        self.active = bool(value)

    def set_password(self, password: str) -> None:
        """Hash and store the user's password."""
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        """Verify a plaintext password against the stored hash."""
        return check_password_hash(self.password_hash, password)

    def __repr__(self) -> str:
        return f"<User {self.username} (admin={self.is_admin})>"
