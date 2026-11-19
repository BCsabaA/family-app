"""Blueprint for Documents Vault (Iratok) module (v9.1.0)."""
from flask import Blueprint

documents_bp = Blueprint("documents", __name__, url_prefix="/documents")

from app.blueprints.documents import routes  # noqa: E402, F401
