"""Authentication routes (login, logout, password change)."""
from urllib.parse import urlsplit
from flask import flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from app.blueprints.auth import auth_bp
from app.extensions import db
from app.models.user import User


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Render login page and authenticate user credentials."""
    if current_user.is_authenticated:
        return redirect(url_for("desktop.index"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        remember = bool(request.form.get("remember"))

        user = db.session.scalar(db.select(User).filter_by(username=username))

        if user is None or not user.check_password(password):
            flash("Invalid username or password.", "danger")
            return render_template("auth/login.html"), 401

        if not user.is_active:
            flash("Your account has been deactivated. Please contact an administrator.", "danger")
            return render_template("auth/login.html"), 403

        login_user(user, remember=remember)
        flash(f"Welcome back, {user.display_name}!", "success")

        next_page = request.args.get("next")
        if not next_page or urlsplit(next_page).netloc != "":
            next_page = url_for("desktop.index")
        return redirect(next_page)

    return render_template("auth/login.html")


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    """Log out the current user and redirect to the login page."""
    logout_user()
    flash("You have been signed out.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/change-password", methods=["POST"])
@login_required
def change_password():
    """Allow an authenticated user to change their own password."""
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not current_user.check_password(current_password):
        flash("Current password is incorrect.", "danger")
        return redirect(url_for("desktop.index"))

    if len(new_password) < 6:
        flash("New password must be at least 6 characters long.", "warning")
        return redirect(url_for("desktop.index"))

    if new_password != confirm_password:
        flash("New passwords do not match.", "warning")
        return redirect(url_for("desktop.index"))

    current_user.set_password(new_password)
    db.session.commit()
    flash("Your password has been updated successfully.", "success")
    return redirect(url_for("desktop.index"))
