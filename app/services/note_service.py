"""Business logic and Markdown file storage service for Family Notes (v6.1.0)."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from flask import current_app
from app.extensions import db
from app.models.note import Note
from app.models.tag import GlobalTag
from app.models.task import TaskProject
from app.services.task_service import resolve_tags, slugify_tag


class NoteServiceError(ValueError):
    """Domain validation error raised by the Note service layer."""


def get_notes_storage_dir() -> Path:
    """Return and ensure the configured directory for storing .md note files."""
    raw_dir = current_app.config.get("NOTES_STORAGE_DIR", "data/notes")
    storage_dir = Path(raw_dir)
    storage_dir.mkdir(parents=True, exist_ok=True)
    return storage_dir


def _build_excerpt(markdown_body: str, max_length: int = 240) -> str:
    """Create a clean plain-text excerpt from a Markdown body for card previews."""
    lines = []
    for raw_line in (markdown_body or "").splitlines():
        stripped = raw_line.strip().lstrip("#*-+>` ")
        if stripped:
            lines.append(stripped)
    joined = " ".join(lines)
    if len(joined) > max_length:
        return joined[: max_length - 1].rstrip() + "…"
    return joined


def format_markdown_with_frontmatter(note: Note, body: str) -> str:
    """Serialize a Note's metadata and Markdown body with YAML frontmatter."""
    project_code = note.project.code if note.project else ""
    tag_names = ", ".join(t.name for t in note.tags)
    updated_iso = (
        note.updated_at.isoformat()
        if note.updated_at
        else datetime.now(timezone.utc).isoformat()
    )
    frontmatter = (
        "---\n"
        f"title: {note.title}\n"
        f"project: {project_code}\n"
        f"tags: [{tag_names}]\n"
        f"pinned: {'true' if note.is_pinned else 'false'}\n"
        f"updated_at: {updated_iso}\n"
        "---\n\n"
    )
    return frontmatter + (body or "").strip() + "\n"


def strip_frontmatter(raw_file_content: str) -> str:
    """Strip YAML frontmatter from raw .md file content and return the Markdown body."""
    if not raw_file_content:
        return ""
    if raw_file_content.startswith("---\n"):
        end_idx = raw_file_content.find("\n---\n", 4)
        if end_idx != -1:
            return raw_file_content[end_idx + 5 :].lstrip("\n").rstrip("\n")
    return raw_file_content.rstrip("\n")


def read_note_body(note: Note) -> str:
    """Read the Markdown body (without frontmatter) of a Note from disk."""
    file_path = get_notes_storage_dir() / note.filename
    if not file_path.exists():
        return note.excerpt or ""
    raw_text = file_path.read_text(encoding="utf-8")
    return strip_frontmatter(raw_text)


def read_note_raw_file(note: Note) -> str:
    """Read the complete .md file (including YAML frontmatter) for download."""
    file_path = get_notes_storage_dir() / note.filename
    if file_path.exists():
        return file_path.read_text(encoding="utf-8")
    return format_markdown_with_frontmatter(note, note.excerpt or "")


def _write_note_file(note: Note, body: str) -> Path:
    """Write the complete Markdown file (with YAML frontmatter) to disk."""
    storage_dir = get_notes_storage_dir()
    file_path = storage_dir / note.filename
    content = format_markdown_with_frontmatter(note, body)
    file_path.write_text(content, encoding="utf-8")
    return file_path


def create_note(
    title: str,
    content: str = "",
    project_id: int | None = None,
    author_id: int | None = None,
    is_pinned: bool = False,
    tag_ids: list[int] | None = None,
    inline_tags: str | None = None,
) -> Note:
    """Create a new Note record in DB and write its .md file to disk."""
    cleaned_title = (title or "").strip()
    if not cleaned_title:
        raise NoteServiceError("Note title is required.")

    slug = slugify_tag(cleaned_title) or "note"
    if project_id:
        project = db.session.get(TaskProject, int(project_id))
        if not project:
            raise NoteServiceError("Selected project does not exist.")
    else:
        project_id = None

    now = datetime.now(timezone.utc)
    note = Note(
        title=cleaned_title[:200],
        slug=slug[:220],
        filename=f"temp-{now.strftime('%Y%m%d%H%M%S%f')}.md",
        excerpt=_build_excerpt(content),
        is_pinned=bool(is_pinned),
        project_id=project_id,
        author_id=author_id,
        created_at=now,
        updated_at=now,
    )
    note.tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tags)
    db.session.add(note)
    db.session.flush()

    # Deterministic, human-readable filename using database ID and slug
    note.filename = f"{note.id:04d}_{note.slug[:80]}.md"
    db.session.commit()

    _write_note_file(note, content)
    return note


def update_note(
    note_id: int,
    title: str,
    content: str = "",
    project_id: int | None = None,
    is_pinned: bool | None = None,
    tag_ids: list[int] | None = None,
    inline_tags: str | None = None,
) -> Note:
    """Update a Note's metadata and rewrite its .md file on disk."""
    note = db.session.get(Note, note_id)
    if not note:
        raise NoteServiceError("Note not found.")

    cleaned_title = (title or "").strip()
    if not cleaned_title:
        raise NoteServiceError("Note title is required.")

    old_path = get_notes_storage_dir() / note.filename
    new_slug = slugify_tag(cleaned_title) or "note"
    new_filename = f"{note.id:04d}_{new_slug[:80]}.md"

    if project_id:
        project = db.session.get(TaskProject, int(project_id))
        if not project:
            raise NoteServiceError("Selected project does not exist.")
    else:
        project_id = None

    note.title = cleaned_title[:200]
    note.slug = new_slug[:220]
    note.filename = new_filename
    note.excerpt = _build_excerpt(content)
    note.project_id = project_id
    if is_pinned is not None:
        note.is_pinned = bool(is_pinned)
    note.updated_at = datetime.now(timezone.utc)
    note.tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tags)

    db.session.commit()

    # Remove old file if slug/filename changed
    if old_path.exists() and old_path.name != new_filename:
        try:
            old_path.unlink()
        except OSError:
            pass

    _write_note_file(note, content)
    return note


def toggle_note_pin(note_id: int) -> Note:
    """Toggle the pinned status of a note and update its .md frontmatter."""
    note = db.session.get(Note, note_id)
    if not note:
        raise NoteServiceError("Note not found.")

    body = read_note_body(note)
    note.is_pinned = not note.is_pinned
    note.updated_at = datetime.now(timezone.utc)
    db.session.commit()
    _write_note_file(note, body)
    return note


def delete_note(note_id: int) -> None:
    """Delete a Note from the database and remove its .md file from disk."""
    note = db.session.get(Note, note_id)
    if not note:
        raise NoteServiceError("Note not found.")

    file_path = get_notes_storage_dir() / note.filename
    db.session.delete(note)
    db.session.commit()

    if file_path.exists():
        try:
            file_path.unlink()
        except OSError:
            pass


def query_notes(
    project_id: int | None = None,
    tag_slug: str | None = None,
    pinned_only: bool = False,
    search_query: str | None = None,
) -> list[Note]:
    """Query notes ordered by pinned status first, then most recently updated."""
    stmt = db.select(Note)

    if project_id:
        stmt = stmt.filter(Note.project_id == int(project_id))

    if pinned_only:
        stmt = stmt.filter(Note.is_pinned.is_(True))

    if tag_slug:
        stmt = stmt.join(Note.tags).filter(GlobalTag.slug == tag_slug.strip().lower())

    if search_query and search_query.strip():
        q = f"%{search_query.strip()}%"
        stmt = stmt.filter(
            db.or_(
                Note.title.ilike(q),
                Note.excerpt.ilike(q),
            )
        )

    stmt = stmt.order_by(Note.is_pinned.desc(), Note.updated_at.desc(), Note.id.desc())
    return list(db.session.scalars(stmt).unique().all())
