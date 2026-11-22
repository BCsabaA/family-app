"""Blueprint for Family Calendar (Naptár) module (v9.4.0)."""
from flask import Blueprint

calendar_bp = Blueprint("calendar", __name__, url_prefix="/calendar")

from app.blueprints.calendar import routes  # noqa: E402, F401
