"""Database model for Markdown Notes (note_items) and GlobalTag associations (v6.1.0)."""
from datetime import datetime, timezone
from app.extensions import db


note_tags = db.Table(
    "note_tags",
    db.Column(
        "note_id",
        db.Integer,
        db.ForeignKey("note_items.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    db.Column(
        "tag_id",
        db.Integer,
        db.ForeignKey("core_tags.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class Note(db.Model):
    """Represents a Markdown note backed by a physical .md file on disk."""

    __tablename__ = "note_items"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    slug = db.Column(db.String(220), nullable=False, index=True)
    filename = db.Column(db.String(255), unique=True, nullable=False)
    excerpt = db.Column(db.String(500), nullable=True)
    is_pinned = db.Column(db.Boolean, default=False, nullable=False, index=True)

    project_id = db.Column(
        db.Integer,
        db.ForeignKey("task_projects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    author_id = db.Column(
        db.Integer,
        db.ForeignKey("core_users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    project = db.relationship("TaskProject", foreign_keys=[project_id])
    author = db.relationship("User", foreign_keys=[author_id])
    tags = db.relationship(
        "GlobalTag",
        secondary=note_tags,
        lazy="subquery",
        backref=db.backref("notes", lazy=True),
    )

    def __repr__(self) -> str:
        return f"<Note {self.id}: {self.title} ({self.filename})>"
