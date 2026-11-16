"""Routes and controllers for Family Notes (v6.2.0)."""
from __future__ import annotations

import markdown
from flask import Response, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user
from app.blueprints.notes import notes_bp
from app.decorators import require_permission
from app.extensions import db
from app.models.note import Note
from app.models.tag import GlobalTag
from app.models.task import TaskProject
from app.services.note_service import (
    NoteServiceError,
    create_note,
    delete_note,
    query_notes,
    read_note_body,
    read_note_raw_file,
    toggle_note_pin,
    update_note,
)


def _redirect_back(default_endpoint: str = "notes.index"):
    """Redirect to the 'next' form/query target if safe, otherwise to default_endpoint."""
    next_url = request.form.get("next") or request.args.get("next")
    if next_url and next_url.startswith("/"):
        return redirect(next_url)
    return redirect(url_for(default_endpoint))


@notes_bp.route("/", methods=["GET"])
@require_permission("notes", "READ")
def index():
    """Render the Notes overview page with project, tag, pinned, and search filters."""
    project_id = request.args.get("project_id", type=int)
    tag_slug = request.args.get("tag", "").strip() or None
    pinned_only = request.args.get("pinned") == "1"
    search_query = request.args.get("q", "").strip() or None

    notes = query_notes(
        project_id=project_id,
        tag_slug=tag_slug,
        pinned_only=pinned_only,
        search_query=search_query,
    )

    projects = db.session.scalars(
        db.select(TaskProject).order_by(TaskProject.code.asc())
    ).all()

    all_tags = db.session.scalars(
        db.select(GlobalTag).order_by(GlobalTag.name.asc())
    ).all()

    return render_template(
        "notes/index.html",
        notes=notes,
        projects=projects,
        all_tags=all_tags,
        selected_project_id=project_id,
        selected_tag=tag_slug,
        pinned_only=pinned_only,
        search_query=search_query or "",
    )


@notes_bp.route("/save", methods=["POST"])
@require_permission("notes", "WRITE")
def save_note():
    """Create a new note or update an existing note (if note_id is provided)."""
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    note_id = request.form.get("note_id", type=int)
    title = request.form.get("title", "").strip()
    content = request.form.get("content", "")
    raw_proj = request.form.get("project_id", "")
    if raw_proj == "":
        project_id = getattr(current_user, "default_project_id", None) if not note_id else None
    elif raw_proj == "0":
        project_id = None
    else:
        project_id = int(raw_proj)

    is_pinned = request.form.get("is_pinned") == "1"
    tag_ids = [int(tid) for tid in request.form.getlist("tag_ids") if tid.isdigit()]
    inline_tags = request.form.get("inline_tags", "").strip()

    try:
        if note_id:
            note = update_note(
                note_id=note_id,
                title=title,
                content=content,
                project_id=project_id,
                is_pinned=is_pinned,
                tag_ids=tag_ids,
                inline_tags=inline_tags,
            )
            msg = f"Note '{note.title}' updated."
        else:
            note = create_note(
                title=title,
                content=content,
                project_id=project_id,
                author_id=current_user.id,
                is_pinned=is_pinned,
                tag_ids=tag_ids,
                inline_tags=inline_tags,
            )
            msg = f"Note '{note.title}' created."

        if is_ajax:
            return jsonify(
                {
                    "status": "ok",
                    "id": note.id,
                    "title": note.title,
                    "download_url": url_for("notes.download_note", note_id=note.id),
                    "message": msg,
                }
            ), 200

        flash(msg, "success")
    except (NoteServiceError, ValueError) as exc:
        if is_ajax:
            return jsonify({"status": "error", "error": str(exc)}), 400
        flash(f"Could not save note: {exc}", "danger")

    return _redirect_back("notes.index")



@notes_bp.route("/<int:note_id>/pin", methods=["POST"])
@require_permission("notes", "WRITE")
def pin_note(note_id: int):
    """Toggle the pinned status of a note."""
    try:
        note = toggle_note_pin(note_id)
        state = "pinned" if note.is_pinned else "unpinned"
        flash(f"Note '{note.title}' {state}.", "info")
    except NoteServiceError as exc:
        flash(f"Could not toggle pin: {exc}", "danger")

    return _redirect_back("notes.index")


@notes_bp.route("/<int:note_id>/delete", methods=["POST"])
@require_permission("notes", "WRITE")
def remove_note(note_id: int):
    """Delete a note and its underlying .md file."""
    try:
        delete_note(note_id)
        flash("Note deleted.", "info")
    except NoteServiceError as exc:
        flash(f"Could not delete note: {exc}", "danger")

    return _redirect_back("notes.index")


@notes_bp.route("/<int:note_id>/download", methods=["GET"])
@require_permission("notes", "READ")
def download_note(note_id: int):
    """Download the raw .md file (with YAML frontmatter) for a note."""
    note = db.session.get(Note, note_id)
    if not note:
        flash("Note not found.", "danger")
        return redirect(url_for("notes.index"))

    raw_md = read_note_raw_file(note)
    return Response(
        raw_md,
        mimetype="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{note.filename}"'
        },
    )


@notes_bp.route("/<int:note_id>/json", methods=["GET"])
@require_permission("notes", "READ")
def note_json(note_id: int):
    """Return a note's full metadata, raw Markdown body, and rendered HTML for the modal editor."""
    note = db.session.get(Note, note_id)
    if not note:
        return jsonify({"error": "Note not found"}), 404

    body = read_note_body(note)
    rendered_html = markdown.markdown(
        body,
        extensions=["fenced_code", "tables", "nl2br"],
    )
    return jsonify(
        {
            "id": note.id,
            "title": note.title,
            "slug": note.slug,
            "filename": note.filename,
            "content": body,
            "rendered_html": rendered_html,
            "is_pinned": note.is_pinned,
            "project_id": note.project_id,
            "tag_ids": [t.id for t in note.tags],
            "tags": [{"id": t.id, "name": t.name, "color_code": t.color_code} for t in note.tags],
            "download_url": url_for("notes.download_note", note_id=note.id),
            "updated_at": note.updated_at.strftime("%Y-%m-%d %H:%M") if note.updated_at else "",
        }
    )


@notes_bp.route("/preview", methods=["POST"])
@require_permission("notes", "READ")
def preview_markdown():
    """Render raw Markdown text into HTML for live preview in the editor."""
    raw_md = request.form.get("content", "") or (request.json or {}).get("content", "")
    rendered_html = markdown.markdown(
        raw_md,
        extensions=["fenced_code", "tables", "nl2br"],
    )
    return jsonify({"html": rendered_html})
