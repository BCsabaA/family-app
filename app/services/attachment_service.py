"""Service layer for managing file attachments on disk and in the database (v7.8.0)."""
from __future__ import annotations

import mimetypes
import uuid
from pathlib import Path
from flask import current_app
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename
from app.extensions import db
from app.models.attachment import ATTACHMENT_ENTITY_TYPES, Attachment

ALLOWED_EXTENSIONS = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".txt",
    ".md",
    ".csv",
    ".xlsx",
    ".docx",
    ".zip",
}


class AttachmentServiceError( ValueError):
    """Raised when an attachment operation fails validation."""


def get_attachments_storage_dir(entity_type: str = "") -> Path:
    """Ensure and return a writable directory path where attachments are stored."""
    base_raw = current_app.config.get("ATTACHMENTS_STORAGE_DIR")
    if base_raw:
        base_dir = Path(base_raw)
    else:
        base_dir = Path(current_app.instance_path) / "attachments"

    target = base_dir / entity_type if entity_type else base_dir
    try:
        target.mkdir(parents=True, exist_ok=True)
        return target
    except OSError:
        fallback_base = Path(current_app.instance_path) / "attachments"
        fallback_target = fallback_base / entity_type if entity_type else fallback_base
        fallback_target.mkdir(parents=True, exist_ok=True)
        return fallback_target



def get_attachment_file_path(attachment: Attachment) -> Path:
    """Return the full filesystem Path for an Attachment record."""
    return get_attachments_storage_dir(attachment.entity_type) / attachment.stored_filename


def save_uploaded_attachment(
    *,
    file_storage: FileStorage | None,
    entity_type: str,
    entity_id: int,
    display_name: str | None = None,
    uploaded_by_id: int | None = None,
) -> Attachment:
    """Validate and save an uploaded file to disk and create its Attachment record."""
    clean_entity_type = (entity_type or "").strip().lower()
    if clean_entity_type not in ATTACHMENT_ENTITY_TYPES:
        raise AttachmentServiceError(f"Unsupported entity type '{entity_type}'.")
    if not entity_id or entity_id <= 0:
        raise AttachmentServiceError("Valid entity_id is required.")
    if file_storage is None or not file_storage.filename:
        raise AttachmentServiceError("No file selected for upload.")

    orig_name = secure_filename(file_storage.filename) or "attachment.bin"
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise AttachmentServiceError(
            f"File extension '{ext or 'none'}' is not allowed. Supported: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
        )

    stored_filename = f"{clean_entity_type}_{entity_id}_{uuid.uuid4().hex[:12]}{ext}"
    dest_dir = get_attachments_storage_dir(clean_entity_type)
    dest_path = dest_dir / stored_filename

    file_storage.save(dest_path)
    file_size = dest_path.stat().st_size
    if file_size == 0:
        dest_path.unlink(missing_ok=True)
        raise AttachmentServiceError("Uploaded file is empty (0 bytes).")

    guessed_mime, _ = mimetypes.guess_type(orig_name)
    mime_type = file_storage.mimetype or guessed_mime or "application/octet-stream"
    clean_display = (display_name or "").strip() or Path(file_storage.filename).stem or orig_name

    att = Attachment(
        entity_type=clean_entity_type,
        entity_id=int(entity_id),
        display_name=clean_display[:160],
        original_filename=orig_name[:255],
        stored_filename=stored_filename,
        mime_type=mime_type[:100],
        file_size=file_size,
        uploaded_by_id=uploaded_by_id,
    )
    db.session.add(att)
    db.session.commit()
    return att


def rename_attachment(attachment_id: int, new_display_name: str) -> Attachment:
    """Rename the display title of an existing attachment."""
    att = db.session.get(Attachment, attachment_id)
    if att is None:
        raise AttachmentServiceError("Attachment not found.")

    clean_name = (new_display_name or "").strip()
    if not clean_name:
        raise AttachmentServiceError("Attachment display name cannot be empty.")

    att.display_name = clean_name[:160]
    db.session.commit()
    return att


def delete_attachment(attachment_id: int) -> None:
    """Delete an attachment's physical file from disk and remove its DB record."""
    att = db.session.get(Attachment, attachment_id)
    if att is None:
        raise AttachmentServiceError("Attachment not found.")

    file_path = get_attachment_file_path(att)
    try:
        if file_path.exists():
            file_path.unlink()
    except OSError:
        pass

    db.session.delete(att)
    db.session.commit()


def get_attachments_map(entity_type: str, entity_ids: list[int] | None = None) -> dict[int, list[Attachment]]:
    """Return a mapping of {entity_id: [Attachment, ...]} for fast template rendering."""
    stmt = (
        db.select(Attachment)
        .filter(Attachment.entity_type == entity_type)
        .order_by(Attachment.created_at.desc(), Attachment.id.desc())
    )
    if entity_ids is not None:
        if not entity_ids:
            return {}
        stmt = stmt.filter(Attachment.entity_id.in_(entity_ids))

    rows = db.session.scalars(stmt).all()
    mapping: dict[int, list[Attachment]] = {}
    for r in rows:
        mapping.setdefault(r.entity_id, []).append(r)
    return mapping
