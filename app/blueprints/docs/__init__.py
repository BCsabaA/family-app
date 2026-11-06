"""Documentation application blueprint package."""
from flask import Blueprint

docs_bp = Blueprint("docs", __name__, url_prefix="/docs")

from app.blueprints.docs import routes  # noqa: E402, F401
