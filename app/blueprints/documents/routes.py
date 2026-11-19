"""Routes for Documents Vault (Iratok): CRUD, filtering, 2-group uploads, inline scan view, and ZIP download (v9.1.0)."""
from datetime import date, timedelta
from flask import abort, flash, redirect, render_template, request, send_file, url_for
from flask_login import current_user
from app.blueprints.documents import documents_bp
from app.decorators import require_permission
from app.extensions import db
from app.models.document import DocumentFile, DocumentRecord, DocumentType
from app.models.inventory import InventoryBin, InventoryLocation
from app.models.note import Note
from app.models.tag import GlobalTag
from app.models.task import TaskProject, TaskItem
from app.models.user import User
from app.services.document_service import (
    DocumentServiceError,
    build_document_zip,
    delete_document_file,
    delete_document_record,
    get_document_file_path,
    save_document_file,
)
from app.services.task_service import resolve_tags


def _parse_date(val: str | None) -> date | None:
    raw = (val or "").strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


@documents_bp.route("/", methods=["GET"])
@require_permission("documents", "READ")
def index():
    """List documents with KPI alerts and multi-criteria collapsible filter bar."""
    q = request.args.get("q", "").strip()
    doc_type_id = request.args.get("doc_type_id", type=int)
    owner_id = request.args.get("owner_id", type=int)
    project_id = request.args.get("project_id", type=int)
    tag_id = request.args.get("tag_id", type=int)
    storage_bin_id = request.args.get("storage_bin_id", type=int)
    expiry_filter = request.args.get("expiry_state", "").strip().upper()
    status_filter = request.args.get("status", "ACTIVE").strip().upper()

    stmt = db.select(DocumentRecord).order_by(DocumentRecord.valid_until.asc().nullslast(), DocumentRecord.title.asc())

    if status_filter in ("ACTIVE", "ARCHIVED"):
        stmt = stmt.filter(DocumentRecord.status == status_filter)
    if q:
        like_q = f"%{q}%"
        stmt = stmt.filter(
            db.or_(
                DocumentRecord.title.ilike(like_q),
                DocumentRecord.document_number.ilike(like_q),
                DocumentRecord.notes.ilike(like_q),
            )
        )
    if doc_type_id:
        stmt = stmt.filter(DocumentRecord.doc_type_id == doc_type_id)
    if owner_id:
        stmt = stmt.filter(DocumentRecord.owner_id == owner_id)
    if project_id:
        stmt = stmt.filter(DocumentRecord.project_id == project_id)
    if storage_bin_id:
        stmt = stmt.filter(DocumentRecord.storage_bin_id == storage_bin_id)
    if tag_id:
        stmt = stmt.filter(DocumentRecord.tags.any(GlobalTag.id == tag_id))

    all_matching = db.session.scalars(stmt).all()

    if expiry_filter in ("EXPIRED", "EXPIRING_SOON", "VALID", "NO_EXPIRY"):
        documents = [d for d in all_matching if d.expiry_state == expiry_filter]
    else:
        documents = all_matching

    # KPI summary across all active documents
    active_docs = db.session.scalars(db.select(DocumentRecord).filter_by(status="ACTIVE")).all()
    kpi = {
        "total_active": len(active_docs),
        "expiring_soon": sum(1 for d in active_docs if d.expiry_state == "EXPIRING_SOON"),
        "expired": sum(1 for d in active_docs if d.expiry_state == "EXPIRED"),
    }

    doc_types = db.session.scalars(db.select(DocumentType).filter_by(is_active=True).order_by(DocumentType.name.asc())).all()
    users = db.session.scalars(db.select(User).filter_by(is_active=True).order_by(User.display_name.asc())).all()
    projects = db.session.scalars(db.select(TaskProject).filter_by(is_active=True).order_by(TaskProject.code.asc())).all()
    tags = db.session.scalars(db.select(GlobalTag).filter_by(is_active=True).order_by(GlobalTag.name.asc())).all()
    bins = db.session.scalars(db.select(InventoryBin).filter_by(is_active=True).order_by(InventoryBin.location_id.asc(), InventoryBin.name.asc())).all()
    locations = db.session.scalars(db.select(InventoryLocation).filter_by(is_active=True).order_by(InventoryLocation.name.asc())).all()
    notes_list = db.session.scalars(db.select(Note).order_by(Note.updated_at.desc())).all()

    return render_template(
        "documents/index.html",
        documents=documents,
        kpi=kpi,
        doc_types=doc_types,
        users=users,
        projects=projects,
        tags=tags,
        bins=bins,
        locations=locations,
        notes_list=notes_list,
    )


@documents_bp.route("/add", methods=["POST"])
@require_permission("documents", "WRITE")
def add_document():
    """Create a new DocumentRecord and optionally upload initial scans/attachments."""
    title = (request.form.get("title") or "").strip()
    doc_type_id = request.form.get("doc_type_id", type=int)
    if not title or not doc_type_id:
        flash("Document title and document type are required.", "danger")
        return redirect(url_for("documents.index"))

    owner_id = request.form.get("owner_id", type=int) or current_user.id
    project_id = request.form.get("project_id", type=int) or None
    note_id = request.form.get("note_id", type=int) or None
    storage_bin_id = request.form.get("storage_bin_id", type=int) or None
    document_number = (request.form.get("document_number") or "").strip()[:100] or None
    valid_from = _parse_date(request.form.get("valid_from"))
    valid_until = _parse_date(request.form.get("valid_until"))
    notes_text = (request.form.get("notes") or "").strip() or None

    doc = DocumentRecord(
        title=title[:160],
        doc_type_id=doc_type_id,
        document_number=document_number,
        owner_id=owner_id,
        valid_from=valid_from,
        valid_until=valid_until,
        project_id=project_id,
        note_id=note_id,
        storage_bin_id=storage_bin_id,
        status="ACTIVE",
        notes=notes_text,
        created_by_id=current_user.id,
    )

    tag_ids = [int(tid) for tid in request.form.getlist("tag_ids") if tid.isdigit()]
    inline_tags = request.form.get("inline_tags", "")
    doc.tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tags)

    resolved_tags = list(db.session.scalars(db.select(GlobalTag).filter(GlobalTag.id.in_(tag_ids))).all()) if tag_ids else []
    if inline_tags.strip():
        resolved_tags.extend(resolve_inline_tags(inline_tags))
    # Deduplicate tags
    seen_ids = set()
    for t in resolved_tags:
        if t.id not in seen_ids:
            doc.tags.append(t)
            seen_ids.add(t.id)

    db.session.add(doc)
    db.session.commit()

    # Optional initial scan files
    scan_tag = (request.form.get("scan_label_tag") or "").strip() or None
    for f in request.files.getlist("scan_files"):
        if f and f.filename:
            try:
                save_document_file(
                    document_id=doc.id,
                    file_storage=f,
                    file_kind="SCAN",
                    label_tag=scan_tag,
                    uploaded_by_id=current_user.id,
                )
            except DocumentServiceError as exc:
                flash(f"Scan upload warning ({f.filename}): {exc}", "warning")

    # Optional initial helper attachments
    for f in request.files.getlist("attachment_files"):
        if f and f.filename:
            try:
                save_document_file(
                    document_id=doc.id,
                    file_storage=f,
                    file_kind="ATTACHMENT",
                    uploaded_by_id=current_user.id,
                )
            except DocumentServiceError as exc:
                flash(f"Attachment upload warning ({f.filename}): {exc}", "warning")

    flash(f"Document '{doc.title}' created.", "success")
    return redirect(url_for("documents.detail", doc_id=doc.id))


@documents_bp.route("/<int:doc_id>", methods=["GET"])
@require_permission("documents", "READ")
def detail(doc_id: int):
    """Render the detailed view of a DocumentRecord with its 2 file groups and edit modal."""
    doc = db.session.get(DocumentRecord, doc_id)
    if doc is None:
        abort(404)

    doc_types = db.session.scalars(db.select(DocumentType).filter_by(is_active=True).order_by(DocumentType.name.asc())).all()
    users = db.session.scalars(db.select(User).filter_by(is_active=True).order_by(User.display_name.asc())).all()
    projects = db.session.scalars(db.select(TaskProject).filter_by(is_active=True).order_by(TaskProject.code.asc())).all()
    tags = db.session.scalars(db.select(GlobalTag).filter_by(is_active=True).order_by(GlobalTag.name.asc())).all()
    bins = db.session.scalars(db.select(InventoryBin).filter_by(is_active=True).order_by(InventoryBin.location_id.asc(), InventoryBin.name.asc())).all()
    notes_list = db.session.scalars(db.select(Note).order_by(Note.updated_at.desc())).all()

    default_reminder_date = None
    if doc.valid_until:
        alert_days = doc.doc_type.default_alert_days if doc.doc_type else 30
        default_reminder_date = doc.valid_until - timedelta(days=alert_days)

    return render_template(
        "documents/detail.html",
        doc=doc,
        doc_types=doc_types,
        users=users,
        projects=projects,
        tags=tags,
        bins=bins,
        notes_list=notes_list,
        default_reminder_date=default_reminder_date,
        today_iso=date.today().isoformat(),
    )



@documents_bp.route("/<int:doc_id>/edit", methods=["POST"])
@require_permission("documents", "WRITE")
def edit_document(doc_id: int):
    """Update a DocumentRecord's metadata."""
    doc = db.session.get(DocumentRecord, doc_id)
    if doc is None:
        abort(404)

    title = (request.form.get("title") or "").strip()
    doc_type_id = request.form.get("doc_type_id", type=int)
    if not title or not doc_type_id:
        flash("Document title and type are required.", "danger")
        return redirect(url_for("documents.detail", doc_id=doc.id))

    doc.title = title[:160]
    doc.doc_type_id = doc_type_id
    doc.document_number = (request.form.get("document_number") or "").strip()[:100] or None
    doc.owner_id = request.form.get("owner_id", type=int) or current_user.id
    doc.valid_from = _parse_date(request.form.get("valid_from"))
    doc.valid_until = _parse_date(request.form.get("valid_until"))
    doc.project_id = request.form.get("project_id", type=int) or None
    doc.note_id = request.form.get("note_id", type=int) or None
    doc.storage_bin_id = request.form.get("storage_bin_id", type=int) or None
    doc.status = (request.form.get("status") or "ACTIVE").strip().upper()
    doc.notes = (request.form.get("notes") or "").strip() or None

    tag_ids = [int(tid) for tid in request.form.getlist("tag_ids") if tid.isdigit()]
    inline_tags = request.form.get("inline_tags", "")
    doc.tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tags)

    resolved_tags = list(db.session.scalars(db.select(GlobalTag).filter(GlobalTag.id.in_(tag_ids))).all()) if tag_ids else []
    if inline_tags.strip():
        resolved_tags.extend(resolve_inline_tags(inline_tags))
    doc.tags.clear()
    seen_ids = set()
    for t in resolved_tags:
        if t.id not in seen_ids:
            doc.tags.append(t)
            seen_ids.add(t.id)

    db.session.commit()
    flash(f"Document '{doc.title}' updated.", "success")
    return redirect(url_for("documents.detail", doc_id=doc.id))


@documents_bp.route("/<int:doc_id>/delete", methods=["POST"])
@require_permission("documents", "WRITE")
def delete_document(doc_id: int):
    """Delete a DocumentRecord and its files."""
    try:
        delete_document_record(doc_id)
        flash("Document and all its files deleted.", "info")
    except DocumentServiceError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("documents.index"))


@documents_bp.route("/<int:doc_id>/upload", methods=["POST"])
@require_permission("documents", "WRITE")
def upload_files(doc_id: int):
    """Upload one or more SCAN or ATTACHMENT files to a DocumentRecord."""
    doc = db.session.get(DocumentRecord, doc_id)
    if doc is None:
        abort(404)

    file_kind = (request.form.get("file_kind") or "SCAN").strip().upper()
    label_tag = (request.form.get("label_tag") or "").strip() or None
    uploaded = request.files.getlist("files")
    saved_count = 0

    for f in uploaded:
        if not f or not f.filename:
            continue
        try:
            save_document_file(
                document_id=doc.id,
                file_storage=f,
                file_kind=file_kind,
                label_tag=label_tag,
                uploaded_by_id=current_user.id,
            )
            saved_count += 1
        except DocumentServiceError as exc:
            flash(f"Upload failed ({f.filename}): {exc}", "danger")

    if saved_count > 0:
        flash(f"Uploaded {saved_count} file(s) to '{doc.title}'.", "success")

    return redirect(url_for("documents.detail", doc_id=doc.id))


@documents_bp.route("/files/<int:file_id>/view", methods=["GET"])
@require_permission("documents", "READ")
def view_file(file_id: int):
    """View a SCAN file inline in a new browser tab. Helper ATTACHMENT files are download-only."""
    doc_file = db.session.get(DocumentFile, file_id)
    if doc_file is None:
        abort(404)
    if not doc_file.is_viewable:
        abort(403)

    fp = get_document_file_path(doc_file)
    if not fp.exists():
        abort(404)

    return send_file(
        fp,
        mimetype=doc_file.mime_type,
        as_attachment=False,
        download_name=doc_file.stored_filename,
    )


@documents_bp.route("/files/<int:file_id>/download", methods=["GET"])
@require_permission("documents", "READ")
def download_file(file_id: int):
    """Download a SCAN or ATTACHMENT file."""
    doc_file = db.session.get(DocumentFile, file_id)
    if doc_file is None:
        abort(404)

    fp = get_document_file_path(doc_file)
    if not fp.exists():
        abort(404)

    dl_name = doc_file.stored_filename if doc_file.file_kind == "SCAN" else doc_file.original_filename
    return send_file(
        fp,
        mimetype=doc_file.mime_type,
        as_attachment=True,
        download_name=dl_name,
    )


@documents_bp.route("/files/<int:file_id>/delete", methods=["POST"])
@require_permission("documents", "WRITE")
def delete_file(file_id: int):
    """Delete an individual DocumentFile."""
    doc_file = db.session.get(DocumentFile, file_id)
    if doc_file is None:
        abort(404)
    doc_id = doc_file.document_id
    try:
        delete_document_file(file_id)
        flash("File deleted.", "info")
    except DocumentServiceError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("documents.detail", doc_id=doc_id))


@documents_bp.route("/<int:doc_id>/download-zip", methods=["GET"])
@require_permission("documents", "READ")
def download_zip(doc_id: int):
    """Download all scans and attachments of a document as a single ZIP archive."""
    doc = db.session.get(DocumentRecord, doc_id)
    if doc is None:
        abort(404)
    if not doc.files:
        flash("This document has no files to package.", "warning")
        return redirect(url_for("documents.detail", doc_id=doc.id))

    zip_buf, zip_name = build_document_zip(doc)
    return send_file(
        zip_buf,
        mimetype="application/zip",
        as_attachment=True,
        download_name=zip_name,
    )

@documents_bp.route("/<int:doc_id>/reminders/add", methods=["POST"])
@require_permission("documents", "WRITE")
def add_reminder_task(doc_id: int):
    """Create a linked TaskItem reminder / renewal task for this DocumentRecord (v9.2.0)."""
    doc = db.session.get(DocumentRecord, doc_id)
    if doc is None:
        abort(404)

    title = (request.form.get("title") or "").strip() or f"Megújítás: {doc.title}"
    due_date = _parse_date(request.form.get("due_date"))
    priority = (request.form.get("priority") or "HIGH").strip().upper()
    assignee_id = request.form.get("assignee_id", type=int) or doc.owner_id or current_user.id
    project_id = request.form.get("project_id", type=int) or doc.project_id
    recurrence_rule = (request.form.get("recurrence_rule") or "").strip().upper() or None
    description = (request.form.get("description") or "").strip() or (
        f"Kapcsolódó irat: {doc.title}" + (f" ({doc.document_number})" if doc.document_number else "")
    )

    task = TaskItem(
        title=title[:200],
        description=description,
        status="TODO",
        priority=priority if priority in ("LOW", "MEDIUM", "HIGH", "URGENT") else "HIGH",
        due_date=due_date,
        project_id=project_id,
        document_id=doc.id,
        creator_id=current_user.id,
        assignee_id=assignee_id,
        recurrence_rule=recurrence_rule,
    )
    # Copy document tags onto the reminder task
    for tag in doc.tags:
        task.tags.append(tag)

    db.session.add(task)
    db.session.commit()
    flash(f"Reminder task '{task.title}' created and linked to '{doc.title}'.", "success")
    return redirect(url_for("documents.detail", doc_id=doc.id))


@documents_bp.route("/<int:doc_id>/renew", methods=["POST"])
@require_permission("documents", "WRITE")
def renew_document(doc_id: int):
    """Archive the current document and create a new ACTIVE renewed version inheriting metadata (v9.2.0)."""
    old_doc = db.session.get(DocumentRecord, doc_id)
    if old_doc is None:
        abort(404)

    new_title = (request.form.get("title") or old_doc.title).strip()[:160]
    new_doc_number = (request.form.get("document_number") or "").strip()[:100] or None
    valid_from = _parse_date(request.form.get("valid_from")) or date.today()
    valid_until = _parse_date(request.form.get("valid_until"))
    notes_text = (request.form.get("notes") or old_doc.notes or "").strip() or None

    # Archive old record
    old_doc.status = "ARCHIVED"

    # Create renewed record
    new_doc = DocumentRecord(
        title=new_title,
        doc_type_id=old_doc.doc_type_id,
        document_number=new_doc_number,
        owner_id=old_doc.owner_id,
        valid_from=valid_from,
        valid_until=valid_until,
        project_id=old_doc.project_id,
        note_id=old_doc.note_id,
        storage_bin_id=old_doc.storage_bin_id,
        status="ACTIVE",
        notes=notes_text,
        created_by_id=current_user.id,
    )
    for tag in old_doc.tags:
        new_doc.tags.append(tag)

    db.session.add(new_doc)
    db.session.commit()

    # Optional initial scan files on renewal
    scan_tag = (request.form.get("scan_label_tag") or "").strip() or None
    for f in request.files.getlist("scan_files"):
        if f and f.filename:
            try:
                save_document_file(
                    document_id=new_doc.id,
                    file_storage=f,
                    file_kind="SCAN",
                    label_tag=scan_tag,
                    uploaded_by_id=current_user.id,
                )
            except DocumentServiceError as exc:
                flash(f"Scan upload warning ({f.filename}): {exc}", "warning")

    flash(f"Archived previous version and created renewed document '{new_doc.title}'.", "success")
    return redirect(url_for("documents.detail", doc_id=new_doc.id))
