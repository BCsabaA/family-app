"""Blueprint for Family Weather Forecast APIs (v9.7.0)."""
from flask import Blueprint

weather_bp = Blueprint("weather", __name__, url_prefix="/weather")

from app.blueprints.weather import routes  # noqa: E402, F401
