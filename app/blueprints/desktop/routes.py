"""Desktop interface routes."""
from flask import render_template
from flask_login import login_required
from app.blueprints.desktop import desktop_bp


@desktop_bp.route("/", methods=["GET"])
@login_required
def index():
    """Render the authenticated user's Web OS desktop environment."""
    return render_template("desktop/index.html")
