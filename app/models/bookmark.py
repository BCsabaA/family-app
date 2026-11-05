"""Personal user bookmark model definition (core_user_bookmarks)."""
from datetime import datetime, timezone
from app.extensions import db


class UserBookmark(db.Model):
    """Represents a private external web shortcut on a user's Desktop."""

    __tablename__ = "core_user_bookmarks"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("core_users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = db.Column(db.String(120), nullable=False)
    target_url = db.Column(db.String(512), nullable=False)
    icon_class = db.Column(db.String(64), nullable=False, default="bi-globe")
    icon_color = db.Column(db.String(32), nullable=False, default="#6c757d")
    sort_order = db.Column(db.Integer, nullable=False, default=100)
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    user = db.relationship("User", backref=db.backref("bookmarks", cascade="all, delete-orphan"))

    def __repr__(self) -> str:
        return f"<UserBookmark {self.name} (user_id={self.user_id})>"
