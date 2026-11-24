"""Application registry model definition (core_applications)."""
from app.extensions import db

#app
class Application(db.Model):
    """Represents an internal Flask module or admin-shared external link."""

    __tablename__ = "core_applications"

    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(64), unique=True, nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    description = db.Column(db.String(255), nullable=True)
    app_type = db.Column(db.String(32), nullable=False, default="internal")
    target_url = db.Column(db.String(512), nullable=False)
    icon_class = db.Column(db.String(64), nullable=False, default="bi-app-indicator")
    icon_color = db.Column(db.String(32), nullable=False, default="#0d6efd")
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    default_sort_order = db.Column(db.Integer, nullable=False, default=100)

    permissions = db.relationship(
        "Permission",
        back_populates="application",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<Application {self.slug} ({self.app_type})>"

class SystemSetting(db.Model):
    """Key-value store for admin-configurable platform settings (e.g. expiry_alert_days)."""

    __tablename__ = "core_settings"

    key = db.Column(db.String(64), primary_key=True)
    value = db.Column(db.String(255), nullable=False)

    def __repr__(self) -> str:
        return f"<SystemSetting {self.key}={self.value}>"
