"""Models for the Documents Vault (Iratok) module (v9.1.0)."""
from datetime import date, datetime, timezone
from app.extensions import db

doc_record_tags = db.Table(
    "doc_record_tags",
    db.Column("document_id", db.Integer, db.ForeignKey("doc_records.id", ondelete="CASCADE"), primary_key=True),
    db.Column("tag_id", db.Integer, db.ForeignKey("core_tags.id", ondelete="CASCADE"), primary_key=True),
)


class DocumentType(db.Model):
    """Expandable master data table for document types (ID Card, Contract, Warranty, Insurance, etc.)."""

    __tablename__ = "doc_types"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False, index=True)
    icon_class = db.Column(db.String(64), nullable=False, default="bi-file-earmark-text")
    color_code = db.Column(db.String(32), nullable=False, default="#6f42c1")
    default_alert_days = db.Column(db.Integer, nullable=False, default=30)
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
        return f"<DocumentType {self.name}>"


class DocumentRecord(db.Model):
    """Represents an official or business document record in the Family Documents Vault."""

    __tablename__ = "doc_records"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(160), nullable=False, index=True)
    doc_type_id = db.Column(
        db.Integer,
        db.ForeignKey("doc_types.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    document_number = db.Column(db.String(100), nullable=True, index=True)
    owner_id = db.Column(
        db.Integer,
        db.ForeignKey("core_users.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
        index=True,
    )
    valid_from = db.Column(db.Date, nullable=True)
    valid_until = db.Column(db.Date, nullable=True, index=True)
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
    storage_bin_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_bins.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status = db.Column(db.String(16), nullable=False, default="ACTIVE", index=True)  # ACTIVE, ARCHIVED
    notes = db.Column(db.Text, nullable=True)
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

    doc_type = db.relationship("DocumentType")
    owner = db.relationship("User", foreign_keys=[owner_id])
    created_by = db.relationship("User", foreign_keys=[created_by_id])
    project = db.relationship("TaskProject")
    linked_note = db.relationship("Note")
    storage_bin = db.relationship("InventoryBin")
    tags = db.relationship("GlobalTag", secondary=doc_record_tags, lazy="selectin")
    files = db.relationship(
        "DocumentFile",
        back_populates="document",
        cascade="all, delete-orphan",
        order_by="DocumentFile.created_at.asc(), DocumentFile.id.asc()",
    )
    tasks = db.relationship(
        "TaskItem",
        back_populates="document",
        order_by="TaskItem.due_date.asc().nullslast(), TaskItem.id.desc()",
    )

    @property
    def scans(self) -> list["DocumentFile"]:
        return [f for f in self.files if f.file_kind == "SCAN"]

    @property
    def helper_attachments(self) -> list["DocumentFile"]:
        return [f for f in self.files if f.file_kind == "ATTACHMENT"]

    @property
    def days_until_expiry(self) -> int | None:
        if not self.valid_until:
            return None
        return (self.valid_until - date.today()).days

    @property
    def expiry_state(self) -> str:
        """Return 'EXPIRED', 'EXPIRING_SOON', 'VALID', or 'NO_EXPIRY'."""
        days = self.days_until_expiry
        if days is None:
            return "NO_EXPIRY"
        if days < 0:
            return "EXPIRED"
        alert_days = self.doc_type.default_alert_days if self.doc_type else 30
        if days <= alert_days:
            return "EXPIRING_SOON"
        return "VALID"

    def __repr__(self) -> str:
        return f"<DocumentRecord #{self.id} {self.title}>"


class DocumentFile(db.Model):
    """Represents a stored scan (PDF/Image, viewable) or helper attachment (download-only) for a DocumentRecord."""

    __tablename__ = "doc_files"

    id = db.Column(db.Integer, primary_key=True)
    document_id = db.Column(
        db.Integer,
        db.ForeignKey("doc_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    file_kind = db.Column(db.String(16), nullable=False, default="SCAN", index=True)  # 'SCAN' or 'ATTACHMENT'
    label_tag = db.Column(db.String(64), nullable=True)  # e.g. 'Előlap', 'Hátlap' (for SCANs)
    stored_filename = db.Column(db.String(255), unique=True, nullable=False)
    original_filename = db.Column(db.String(255), nullable=False)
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

    document = db.relationship("DocumentRecord", back_populates="files")
    uploaded_by = db.relationship("User", foreign_keys=[uploaded_by_id])

    @property
    def is_viewable(self) -> bool:
        """Only SCAN files (PDF or images) are viewable inline in the browser."""
        return self.file_kind == "SCAN"

    @property
    def is_image(self) -> bool:
        return (self.mime_type or "").lower().startswith("image/")

    @property
    def is_pdf(self) -> bool:
        return (self.mime_type or "").lower() == "application/pdf" or self.original_filename.lower().endswith(".pdf")

    @property
    def human_size(self) -> str:
        size = float(self.file_size or 0)
        for unit in ("B", "KB", "MB", "GB"):
            if size < 1024.0 or unit == "GB":
                return f"{int(size)} B" if unit == "B" else f"{size:.1f} {unit}"
            size /= 1024.0
        return f"{self.file_size} B"

    def __repr__(self) -> str:
        return f"<DocumentFile #{self.id} {self.file_kind} {self.stored_filename}>"
