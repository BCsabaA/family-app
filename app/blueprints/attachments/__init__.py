"""Blueprint for centralized File Attachments (upload, download, inline view, rename, delete — v7.8.0)."""
from flask import Blueprint

attachments_bp = Blueprint("attachments", __name__, url_prefix="/attachments")

from app.blueprints.attachments import routes  # noqa: E402, F401
