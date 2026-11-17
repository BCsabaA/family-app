"""Routes for uploading, viewing, downloading, renaming, and deleting attachments (v7.8.0)."""
from flask import abort, flash, redirect, request, send_file, url_for
from flask_login import current_user, login_required
from app.blueprints.attachments import attachments_bp
from app.extensions import db
from app.models.attachment import Attachment
from app.services.attachment_service import (
    AttachmentServiceError,
    delete_attachment,
    get_attachment_file_path,
    rename_attachment,
    save_uploaded_attachment,
)


def _redirect_back(default_endpoint: str = "desktop.index"):
    next_url = request.form.get("next") or request.args.get("next")
    if next_url and next_url.startswith("/"):
        return redirect(next_url)
    return redirect(request.referrer or url_for(default_endpoint))


@attachments_bp.route("/upload", methods=["POST"])
@login_required
def upload():
    """Upload a new file attachment for an entity (transaction, inventory_item, task, project)."""
    entity_type = request.form.get("entity_type", "").strip().lower()
    entity_id = request.form.get("entity_id", type=int)
    display_name = request.form.get("display_name", "").strip() or None
    file_obj = request.files.get("file")

    try:
        att = save_uploaded_attachment(
            file_storage=file_obj,
            entity_type=entity_type,
            entity_id=entity_id or 0,
            display_name=display_name,
            uploaded_by_id=current_user.id,
        )
        flash(f"Attachment '{att.display_name}' uploaded.", "success")
    except AttachmentServiceError as exc:
        flash(f"Upload failed: {exc}", "danger")

    return _redirect_back()


@attachments_bp.route("/<int:attachment_id>/download", methods=["GET"])
@login_required
def download(attachment_id: int):
    """Download an attachment file to the user's device."""
    att = db.session.get(Attachment, attachment_id)
    if att is None:
        abort(404)

    file_path = get_attachment_file_path(att)
    if not file_path.exists():
        abort(404)

    return send_file(
        file_path,
        mimetype=att.mime_type,
        as_attachment=True,
        download_name=att.original_filename,
    )


@attachments_bp.route("/<int:attachment_id>/view", methods=["GET"])
@login_required
def view_inline(attachment_id: int):
    """Display an attachment inline in the browser (e.g. receipt images or PDFs)."""
    att = db.session.get(Attachment, attachment_id)
    if att is None:
        abort(404)

    file_path = get_attachment_file_path(att)
    if not file_path.exists():
        abort(404)

    return send_file(
        file_path,
        mimetype=att.mime_type,
        as_attachment=False,
        download_name=att.original_filename,
    )


@attachments_bp.route("/<int:attachment_id>/rename", methods=["POST"])
@login_required
def rename(attachment_id: int):
    """Rename the display title of an attachment."""
    new_name = request.form.get("display_name", "").strip()
    try:
        att = rename_attachment(attachment_id, new_name)
        flash(f"Attachment renamed to '{att.display_name}'.", "success")
    except AttachmentServiceError as exc:
        flash(str(exc), "danger")

    return _redirect_back()


@attachments_bp.route("/<int:attachment_id>/delete", methods=["POST"])
@login_required
def delete(attachment_id: int):
    """Delete an attachment from disk and DB."""
    try:
        delete_attachment(attachment_id)
        flash("Attachment deleted.", "info")
    except AttachmentServiceError as exc:
        flash(str(exc), "danger")

    return _redirect_back()
