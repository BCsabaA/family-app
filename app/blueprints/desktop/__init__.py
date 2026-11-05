"""Desktop (Web OS main interface) blueprint package."""
from flask import Blueprint

desktop_bp = Blueprint("desktop", __name__)

from app.blueprints.desktop import routes  # noqa: E402, F401
