"""Global Tag model definition (core_tags)."""
from datetime import datetime, timezone
from app.extensions import db


class GlobalTag(db.Model):
    """Represents a global tag shared across the entire family-app platform."""

    __tablename__ = "core_tags"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(64), unique=True, nullable=False)
    slug = db.Column(db.String(64), unique=True, nullable=False, index=True)
    color_code = db.Column(db.String(32), nullable=False, default="#0dcaf0")
    icon_class = db.Column(db.String(64), nullable=False, default="bi-tag-fill")
    description = db.Column(db.String(255), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_by_id = db.Column(
        db.Integer,
        db.ForeignKey("core_users.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    created_by = db.relationship("User", foreign_keys=[created_by_id])


    def __repr__(self) -> str:
        return f"<GlobalTag {self.name} ({self.slug})>"
