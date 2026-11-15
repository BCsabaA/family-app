"""Centralized Master Data Hub Blueprint package (v7.1.0)."""
from flask import Blueprint

master_data_bp = Blueprint("master_data", __name__, url_prefix="/master-data")

from app.blueprints.master_data import routes  # noqa: E402, F401
