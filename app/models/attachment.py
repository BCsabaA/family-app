"""Model for cross-module File Attachments (receipts, invoices, warranties, manuals, photos — v7.8.0)."""
from datetime import datetime, timezone
from app.extensions import db

ATTACHMENT_ENTITY_TYPES = ("transaction", "inventory_item", "task", "project")


class Attachment(db.Model):
    """Represents a file attachment linked to a Transaction, InventoryItem, TaskItem, or TaskProject."""

    __tablename__ = "core_attachments"

    id = db.Column(db.Integer, primary_key=True)
    entity_type = db.Column(db.String(32), nullable=False, index=True)  # 'transaction', 'inventory_item', etc.
    entity_id = db.Column(db.Integer, nullable=False, index=True)
    display_name = db.Column(db.String(160), nullable=False)
    original_filename = db.Column(db.String(255), nullable=False)
    stored_filename = db.Column(db.String(255), unique=True, nullable=False)
    mime_type = db.Column(db.String(100), nullable=False, default="application/octet-stream")
    file_size = db.Column(db.Integer, nullable=False, default=0)
    uploaded_by_id = db.Column(
        db.Integer,
        db.ForeignKey("core_users.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    uploaded_by = db.relationship("User", foreign_keys=[uploaded_by_id])

    @property
    def is_image(self) -> bool:
        """Return True if the attachment is an inline-viewable image."""
        return (self.mime_type or "").lower().startswith("image/")

    @property
    def is_pdf(self) -> bool:
        """Return True if the attachment is a PDF document."""
        return (self.mime_type or "").lower() == "application/pdf" or self.original_filename.lower().endswith(".pdf")

    @property
    def human_size(self) -> str:
        """Return human-readable file size."""
        size = float(self.file_size or 0)
        for unit in ("B", "KB", "MB", "GB"):
            if size < 1024.0 or unit == "GB":
                return f"{int(size)} B" if unit == "B" else f"{size:.1f} {unit}"
            size /= 1024.0
        return f"{self.file_size} B"

    def __repr__(self) -> str:
        return f"<Attachment #{self.id} {self.display_name} ({self.entity_type}:{self.entity_id})>"
