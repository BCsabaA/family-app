"""Family Notes Blueprint package (v6.2.0)."""
from flask import Blueprint

notes_bp = Blueprint("notes", __name__, url_prefix="/notes")

from app.blueprints.notes import routes  # noqa: E402, F401
