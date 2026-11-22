"""Models for the Family Calendar (Naptár) module (v9.4.0)."""
from datetime import datetime, timezone
from app.extensions import db

cal_event_tags = db.Table(
    "cal_event_tags",
    db.Column("event_id", db.Integer, db.ForeignKey("cal_events.id", ondelete="CASCADE"), primary_key=True),
    db.Column("tag_id", db.Integer, db.ForeignKey("core_tags.id", ondelete="CASCADE"), primary_key=True),
)

cal_event_participants = db.Table(
    "cal_event_participants",
    db.Column("event_id", db.Integer, db.ForeignKey("cal_events.id", ondelete="CASCADE"), primary_key=True),
    db.Column("user_id", db.Integer, db.ForeignKey("core_users.id", ondelete="CASCADE"), primary_key=True),
)


class CalendarCategory(db.Model):
    """Expandable master data table for calendar event categories."""

    __tablename__ = "cal_categories"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False, index=True)
    icon_class = db.Column(db.String(64), nullable=False, default="bi-calendar-event")
    color_code = db.Column(db.String(32), nullable=False, default="#0d6efd")
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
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
        return f"<CalendarCategory {self.name}>"


class CalendarEvent(db.Model):
    """Represents a family calendar event (all-day or timed, single or multi-day, with cross-module links)."""

    __tablename__ = "cal_events"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(160), nullable=False, index=True)
    category_id = db.Column(
        db.Integer,
        db.ForeignKey("cal_categories.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    start_at = db.Column(db.DateTime, nullable=False, index=True)
    end_at = db.Column(db.DateTime, nullable=True, index=True)
    is_all_day = db.Column(db.Boolean, nullable=False, default=True)
    location = db.Column(db.String(200), nullable=True)
    description = db.Column(db.Text, nullable=True)
    recurrence_rule = db.Column(db.String(32), nullable=True)  # NONE, WEEKLY, MONTHLY, YEARLY (expanded in v9.5.0)

    owner_id = db.Column(
        db.Integer,
        db.ForeignKey("core_users.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
        index=True,
    )
    project_id = db.Column(
        db.Integer,
        db.ForeignKey("task_projects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    note_id = db.Column(
        db.Integer,
        db.ForeignKey("note_items.id", ondelete="SET NULL"),
        nullable=True,
    )
    document_id = db.Column(
        db.Integer,
        db.ForeignKey("doc_records.id", ondelete="SET NULL"),
        nullable=True,
    )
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
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    category = db.relationship("CalendarCategory")
    owner = db.relationship("User", foreign_keys=[owner_id])
    created_by = db.relationship("User", foreign_keys=[created_by_id])
    project = db.relationship("TaskProject")
    linked_note = db.relationship("Note")
    linked_document = db.relationship("DocumentRecord")
    tags = db.relationship("GlobalTag", secondary=cal_event_tags, lazy="selectin")
    participants = db.relationship("User", secondary=cal_event_participants, lazy="selectin")

    @property
    def start_date(self):
        return self.start_at.date() if self.start_at else None

    @property
    def end_date(self):
        if self.end_at:
            return self.end_at.date()
        return self.start_date

    def __repr__(self) -> str:
        return f"<CalendarEvent #{self.id} {self.title}>"
