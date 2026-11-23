"""Task Manager model definitions (task_projects, task_items, task_subtasks, and association tables)."""
from datetime import datetime, timezone
from app.extensions import db

# Many-to-Many association tables (must use db.Table)
project_tags = db.Table(
    "task_project_tags",
    db.Column("project_id", db.Integer, db.ForeignKey("task_projects.id", ondelete="CASCADE"), primary_key=True),
    db.Column("tag_id", db.Integer, db.ForeignKey("core_tags.id", ondelete="CASCADE"), primary_key=True),
)

task_tags = db.Table(
    "task_item_tags",
    db.Column("task_id", db.Integer, db.ForeignKey("task_items.id", ondelete="CASCADE"), primary_key=True),
    db.Column("tag_id", db.Integer, db.ForeignKey("core_tags.id", ondelete="CASCADE"), primary_key=True),
)


class TaskProject(db.Model):
    """Represents a project grouping for tasks."""

    __tablename__ = "task_projects"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(16), unique=True, nullable=False, index=True)
    name = db.Column(db.String(120), unique=True, nullable=False)
    description = db.Column(db.String(500), nullable=True)
    status = db.Column(db.String(20), nullable=False, default="ACTIVE", index=True)  # PLANNED, ACTIVE, ON_HOLD, COMPLETED, ARCHIVED
    color_code = db.Column(db.String(32), nullable=False, default="#0d6efd")
    icon_class = db.Column(db.String(64), nullable=False, default="bi-kanban")
    owner_id = db.Column(db.Integer, db.ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True)
    due_date = db.Column(db.Date, nullable=True, index=True)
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

    owner = db.relationship("User", foreign_keys=[owner_id])
    created_by = db.relationship("User", foreign_keys=[created_by_id])
    tasks = db.relationship("TaskItem", back_populates="project", cascade="all, delete-orphan")
    tags = db.relationship("GlobalTag", secondary=project_tags, lazy="subquery", backref=db.backref("projects", lazy=True))

    def __repr__(self) -> str:
        return f"<TaskProject {self.code} ({self.name})>"


class TaskItem(db.Model):
    """Represents a task item in the task manager."""

    __tablename__ = "task_items"

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("task_projects.id", ondelete="SET NULL"), nullable=True, index=True)
    document_id = db.Column(
        db.Integer,
        db.ForeignKey("doc_records.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    is_reviewed = db.Column(db.Boolean, nullable=False, default=False, index=True)

    title = db.Column(db.String(200), nullable=False, index=True)
    description = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="TODO", index=True)  # TODO, IN_PROGRESS, BLOCKED, DONE, CANCELLED
    priority = db.Column(db.String(16), nullable=False, default="MEDIUM", index=True)  # LOW, MEDIUM, HIGH, CRITICAL
    creator_id = db.Column(db.Integer, db.ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True)
    assignee_id = db.Column(db.Integer, db.ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True, index=True)
    due_date = db.Column(db.Date, nullable=True, index=True)
    estimated_minutes = db.Column(db.Integer, nullable=True)  # Tervezett időkeret percekben
    recurrence_rule = db.Column(db.String(32), nullable=True)  # NONE, DAILY, WEEKLY, MONTHLY, YEARLY
    recurrence_interval = db.Column(db.Integer, nullable=False, default=1)
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)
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

    project = db.relationship("TaskProject", back_populates="tasks")
    document = db.relationship("DocumentRecord", back_populates="tasks")
    creator = db.relationship("User", foreign_keys=[creator_id])
    assignee = db.relationship("User", foreign_keys=[assignee_id])
    subtasks = db.relationship("TaskSubtask", back_populates="task", cascade="all, delete-orphan")
    tags = db.relationship("GlobalTag", secondary=task_tags, lazy="subquery", backref=db.backref("tasks", lazy=True))

    def __repr__(self) -> str:
        return f"<TaskItem #{self.id} {self.title} ({self.status})>"


class TaskSubtask(db.Model):
    """Represents an optional checklist item inside a task."""

    __tablename__ = "task_subtasks"

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("task_items.id", ondelete="CASCADE"), nullable=False, index=True)
    title = db.Column(db.String(255), nullable=False)
    is_completed = db.Column(db.Boolean, nullable=False, default=False)
    sort_order = db.Column(db.Integer, nullable=False, default=100)

    task = db.relationship("TaskItem", back_populates="subtasks")

    def __repr__(self) -> str:
        return f"<TaskSubtask {self.title} (done={self.is_completed})>"

