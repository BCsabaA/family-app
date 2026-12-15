"""Service layer for Documents Vault (Iratok): flat timestamped storage, 2-group uploads, and ZIP export (v9.1.0)."""
from __future__ import annotations

import io
import mimetypes
import re
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from flask import current_app
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename
from app.extensions import db
from app.models.document import DocumentFile, DocumentRecord, DocumentType

SCAN_ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif"}
ATTACHMENT_ALLOWED_EXTENSIONS = {
    ".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif",
    ".doc", ".docx", ".xls", ".xlsx", ".odt", ".ods",
    ".txt", ".md", ".csv", ".eml", ".msg", ".zip", ".7z", ".rar",
}

DEFAULT_DOCUMENT_TYPES = [
    ("Személyi igazolvány", "bi-person-vcard-fill", "#0d6efd", 60),
    ("Útlevél / Jogosítvány", "bi-passport-fill", "#6610f2", 90),
    ("Szerződés", "bi-file-earmark-ruled-fill", "#198754", 30),
    ("Garancialevél", "bi-shield-check", "#fd7e14", 30),
    ("Biztosítás", "bi-umbrella-fill", "#0dcaf0", 45),
    ("Anyakönyvi kivonat", "bi-award-fill", "#d63384", 0),
    ("Szakmai képzés / Bizonyítvány", "bi-mortarboard-fill", "#ffc107", 30),
    ("Egyéb okmány", "bi-file-earmark-lock2-fill", "#6c757d", 30),
]


class DocumentServiceError(ValueError):
    """Raised when a document operation fails validation."""


def ensure_default_document_types() -> None:
    """Idempotently seed default DocumentType rows."""
    for name, icon_class, color_code, alert_days in DEFAULT_DOCUMENT_TYPES:
        existing = db.session.scalar(db.select(DocumentType).filter_by(name=name))
        if not existing:
            db.session.add(
                DocumentType(
                    name=name,
                    icon_class=icon_class,
                    color_code=color_code,
                    default_alert_days=alert_days,
                    is_active=True,
                )
            )
    db.session.commit()


def get_documents_storage_dir() -> Path:
    """Ensure and return the flat directory where all document scans and attachments are stored."""
    base_raw = current_app.config.get("DOCUMENTS_STORAGE_DIR")
    target = Path(base_raw) if base_raw else (Path(current_app.instance_path) / "documents")
    try:
        target.mkdir(parents=True, exist_ok=True)
        return target
    except OSError:
        fallback = Path(current_app.instance_path) / "documents"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def get_document_file_path(doc_file: DocumentFile) -> Path:
    """Return full filesystem Path for a DocumentFile, falling back to instance/documents if needed."""
    primary = get_documents_storage_dir() / doc_file.stored_filename
    if primary.exists():
        return primary
    fallback = Path(current_app.instance_path) / "documents" / doc_file.stored_filename
    if fallback.exists():
        return fallback
    return primary


def save_document_file(
    *,
    document_id: int,
    file_storage: FileStorage | None,
    file_kind: str = "SCAN",
    label_tag: str | None = None,
    uploaded_by_id: int | None = None,
) -> DocumentFile:
    """Validate and save a document file into the flat folder using a timestamp-based filename."""
    clean_kind = (file_kind or "SCAN").strip().upper()
    if clean_kind not in ("SCAN", "ATTACHMENT"):
        raise DocumentServiceError("Invalid file kind. Must be SCAN or ATTACHMENT.")

    if file_storage is None or not file_storage.filename:
        raise DocumentServiceError("No file selected.")

    orig_name = secure_filename(file_storage.filename) or "document.bin"
    ext = Path(orig_name).suffix.lower()

    if clean_kind == "SCAN" and ext not in SCAN_ALLOWED_EXTENSIONS:
        raise DocumentServiceError(
            f"Official scans only allow PDF or image files ({', '.join(sorted(SCAN_ALLOWED_EXTENSIONS))})."
        )
    if clean_kind == "ATTACHMENT" and ext not in ATTACHMENT_ALLOWED_EXTENSIONS:
        raise DocumentServiceError(f"File extension '{ext or 'none'}' is not allowed for attachments.")

    # Flat timestamped filename: YYYYMMDD_HHMMSS_<4hex>.<ext>
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    stored_filename = f"{ts}_{uuid.uuid4().hex[:4]}{ext}"
    dest_path = get_documents_storage_dir() / stored_filename

    file_storage.save(dest_path)
    file_size = dest_path.stat().st_size
    if file_size == 0:
        dest_path.unlink(missing_ok=True)
        raise DocumentServiceError("Uploaded file is empty (0 bytes).")

    guessed_mime, _ = mimetypes.guess_type(orig_name)
    mime_type = file_storage.mimetype or guessed_mime or "application/octet-stream"
    clean_tag = (label_tag or "").strip()[:64] or None

    doc_file = DocumentFile(
        document_id=document_id,
        file_kind=clean_kind,
        label_tag=clean_tag if clean_kind == "SCAN" else None,
        stored_filename=stored_filename,
        original_filename=orig_name[:255],
        mime_type=mime_type[:100],
        file_size=file_size,
        uploaded_by_id=uploaded_by_id,
    )
    db.session.add(doc_file)
    db.session.commit()
    return doc_file


def delete_document_file(file_id: int) -> None:
    """Delete a DocumentFile from disk and DB."""
    doc_file = db.session.get(DocumentFile, file_id)
    if not doc_file:
        raise DocumentServiceError("Document file not found.")
    file_path = get_document_file_path(doc_file)
    try:
        if file_path.exists():
            file_path.unlink()
    except OSError:
        pass
    db.session.delete(doc_file)
    db.session.commit()


def delete_document_record(document_id: int) -> None:
    """Delete a DocumentRecord and all its physical files from disk."""
    doc = db.session.get(DocumentRecord, document_id)
    if not doc:
        raise DocumentServiceError("Document not found.")
    for f in list(doc.files):
        fp = get_document_file_path(f)
        try:
            if fp.exists():
                fp.unlink()
        except OSError:
            pass
    db.session.delete(doc)
    db.session.commit()


def build_document_zip(doc: DocumentRecord) -> tuple[io.BytesIO, str]:
    """Package all scans and helper attachments of a DocumentRecord into an in-memory ZIP archive."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        scan_idx = 1
        for f in doc.scans:
            fp = get_document_file_path(f)
            if not fp.exists():
                continue
            tag_slug = re.sub(r"[^A-Za-z0-9_-]+", "_", (f.label_tag or "scan")).strip("_") or "scan"
            arcname = f"scans/{scan_idx:02d}_{tag_slug}_{f.stored_filename}"
            zf.write(fp, arcname=arcname)
            scan_idx += 1

        seen_att_names: set[str] = set()
        for f in doc.helper_attachments:
            fp = get_document_file_path(f)
            if not fp.exists():
                continue
            base_name = f.original_filename
            if base_name in seen_att_names:
                base_name = f"{f.id}_{base_name}"
            seen_att_names.add(base_name)
            zf.write(fp, arcname=f"attachments/{base_name}")

    buf.seek(0)
    safe_title = re.sub(r"[^A-Za-z0-9_-]+", "_", doc.title).strip("_") or f"document_{doc.id}"
    return buf, f"{safe_title}.zip"
