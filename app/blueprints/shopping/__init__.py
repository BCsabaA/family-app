"""Shopping List blueprint package."""
from flask import Blueprint

shopping_bp = Blueprint("shopping", __name__, url_prefix="/shopping")

from app.blueprints.shopping import routes  # noqa: E402, F401
