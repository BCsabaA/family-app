"""Documentation reader routes rendering repository /docs/*.md files."""
from pathlib import Path
import markdown
from flask import abort, current_app, render_template
from flask_babel import gettext as _
from app.blueprints.docs import docs_bp
from app.decorators import require_permission

PREFERRED_DOC_ORDER = [
    "SPECIFICATION.md",
    "ARCHITECTURE.md",
    "SETUP.md",
    "CHANGELOG.md",
]


def _get_docs_directory() -> Path:
    """Resolve the absolute path to the project's /docs directory."""
    configured = current_app.config.get("DOCS_DIR")
    if configured:
        return Path(configured).resolve()
    return (Path(current_app.root_path).parent / "docs").resolve()


def _list_markdown_files(docs_dir: Path) -> list[dict[str, str]]:
    """Return available .md files ordered by priority then alphabetically."""
    if not docs_dir.exists() or not docs_dir.is_dir():
        return []

    found_files = {p.name: p for p in docs_dir.glob("*.md") if p.is_file()}
    ordered_names: list[str] = []

    for preferred in PREFERRED_DOC_ORDER:
        if preferred in found_files:
            ordered_names.append(preferred)

    for name in sorted(found_files.keys()):
        if name not in ordered_names:
            ordered_names.append(name)

    result = []
    for filename in ordered_names:
        stem = filename[:-3]
        title = stem.replace("_", " ").replace("-", " ").title()
        result.append(
            {
                "filename": filename,
                "slug": stem.lower(),
                "title": title,
            }
        )
    return result


@docs_bp.route("", methods=["GET"])
@docs_bp.route("/", methods=["GET"])
@docs_bp.route("/<string:doc_slug>", methods=["GET"])
@require_permission("docs", "READ")
def index(doc_slug: str | None = None):
    """Render the selected Markdown document inside the Documentation App."""
    docs_dir = _get_docs_directory()
    available_docs = _list_markdown_files(docs_dir)

    if not available_docs:
        return render_template(
            "docs/index.html",
            available_docs=[],
            active_doc=None,
            rendered_html=f"<p class='text-secondary mb-0'>{_('No documentation files found in')} <code>/docs</code>.</p>",
        )

    selected_doc = None
    if doc_slug is None:
        selected_doc = available_docs[0]
    else:
        normalized_slug = doc_slug.strip().lower()
        if normalized_slug.endswith(".md"):
            normalized_slug = normalized_slug[:-3]
        for doc_meta in available_docs:
            if doc_meta["slug"] == normalized_slug:
                selected_doc = doc_meta
                break

    if selected_doc is None:
        abort(404)

    target_path = (docs_dir / selected_doc["filename"]).resolve()
    if target_path.parent != docs_dir or not target_path.is_file():
        abort(404)

    raw_markdown = target_path.read_text(encoding="utf-8")
    rendered_html = markdown.markdown(
        raw_markdown,
        extensions=["fenced_code", "tables", "toc", "nl2br"],
    )

    return render_template(
        "docs/index.html",
        available_docs=available_docs,
        active_doc=selected_doc,
        rendered_html=rendered_html,
    )
