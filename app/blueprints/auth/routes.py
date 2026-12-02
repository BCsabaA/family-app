"""Authentication routes (login, logout, password change)."""
from urllib.parse import urlsplit
from flask import current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_wtf.csrf import generate_csrf
from flask_login import current_user, login_required, login_user, logout_user
from app.blueprints.auth import auth_bp
from app.extensions import db
from app.models.user import User
from flask_babel import gettext as _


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
            flash(_("Invalid username or password."), "danger")
            return render_template("auth/login.html"), 401

        if not user.is_active:
            flash(_("Your account has been deactivated. Please contact an administrator."), "danger")
            return render_template("auth/login.html"), 403

        login_user(user, remember=remember)
        flash(_("Welcome back, %(name)s!", name=user.display_name), "success")
        next_page = request.args.get("next")
        if not next_page or urlsplit(next_page).netloc != "":
            next_page = url_for("desktop.index")
        return redirect(next_page)

    return render_template("auth/login.html")

@auth_bp.route("/logout", methods=["GET", "POST"])
@login_required
def logout():
    """Log out the current user via GET or POST and redirect to the login page."""
    logout_user()
    flash(_("You have been signed out."), "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/change-password", methods=["POST"])
@login_required
def change_password():
    """Allow an authenticated user to change their own password."""
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")
    next_url = (request.form.get("next") or "").strip()
    target = next_url if (next_url.startswith("/") and not next_url.startswith("//")) else url_for("desktop.index")

    if not current_user.check_password(current_password):
        flash(_("Current password is incorrect."), "danger")
        return redirect(target)

    if len(new_password) < 6:
        flash(_("New password must be at least 6 characters long."), "warning")
        return redirect(target)

    if new_password != confirm_password:
        flash(_("New passwords do not match."), "warning")
        return redirect(target)

    current_user.set_password(new_password)
    db.session.commit()
    flash(_("Your password has been updated successfully."), "success")
    return redirect(target)


@auth_bp.route("/session-status", methods=["GET"])
def session_status():
    """Lightweight JSON endpoint for silent CSRF token refresh and expired-session detection (v10.1.0)."""
    if not current_user.is_authenticated:
        return jsonify({"authenticated": False}), 200
    return jsonify({"authenticated": True, "csrf_token": generate_csrf()}), 200

@auth_bp.route("/settings", methods=["GET", "POST"])
@login_required
def user_settings():
    """Manage user default preferences and quick capture rules."""
    from app.models.finance import Wallet, Payee, FinanceCategory
    from app.models.task import TaskProject
    from app.models.shopping import Country, Currency, ShoppingList
    from app.models.inventory import InventoryBin

    if request.method == "POST":
        try:
            current_user.default_wallet_id = request.form.get("default_wallet_id", type=int) or None
            current_user.default_project_id = request.form.get("default_project_id", type=int) or None
            current_user.default_shopping_list_id = request.form.get("default_shopping_list_id", type=int) or None
            current_user.default_bin_id = request.form.get("default_bin_id", type=int) or None
            current_user.default_payee_id = request.form.get("default_payee_id", type=int) or None
            current_user.default_category_id = request.form.get("default_category_id", type=int) or None
            current_user.default_country_code = (request.form.get("default_country_code") or "HU").strip().upper()[:2] or None
            current_user.default_currency_code = (request.form.get("default_currency_code") or "HUF").strip().upper()[:3] or None

            current_user.quick_task_pending = bool(request.form.get("quick_task_pending"))
            current_user.quick_transaction_pending = bool(request.form.get("quick_transaction_pending"))
            current_user.quick_receive_pending = bool(request.form.get("quick_receive_pending"))
            
            week_start = request.form.get("week_start_day", type=int)
            if week_start in range(7):
                current_user.week_start_day = week_start

            raw_city = (request.form.get("weather_city") or "").strip()[:120]
            if raw_city:
                old_city = (current_user.weather_city or "").strip()
                current_user.weather_city = raw_city
                raw_lat = request.form.get("weather_lat", "").strip()
                raw_lon = request.form.get("weather_lon", "").strip()
                if raw_lat and raw_lon:
                    try:
                        current_user.weather_lat = float(raw_lat)
                        current_user.weather_lon = float(raw_lon)
                    except ValueError:
                        pass
                elif raw_city.lower() != old_city.lower():
                    current_user.weather_lat = None
                    current_user.weather_lon = None
            raw_lang = (request.form.get("language") or "").strip().lower()
            supported_langs = current_app.config.get("BABEL_SUPPORTED_LOCALES", ["en", "hu"])
            if raw_lang in supported_langs:
                current_user.language = raw_lang
            if "show_desktop_apps_submitted" in request.form:
                current_user.show_desktop_apps = bool(request.form.get("show_desktop_apps"))
            
            db.session.commit()
            flash(_("User preferences updated successfully."), "success")
        except Exception as exc:
            db.session.rollback()
            flash(_("Could not update preferences: %(error)s", error=exc), "danger")
            return redirect(url_for("auth.user_settings"))

    wallets = db.session.scalars(db.select(Wallet).filter_by(is_active=True).order_by(Wallet.name.asc())).all()
    projects = db.session.scalars(db.select(TaskProject).filter_by(status="ACTIVE", is_active=True).order_by(TaskProject.name.asc())).all()
    shopping_lists = db.session.scalars(db.select(ShoppingList).filter_by(status="ACTIVE").order_by(ShoppingList.name.asc())).all()
    bins = db.session.scalars(db.select(InventoryBin).filter_by(is_active=True).order_by(InventoryBin.name.asc())).all()
    payees = db.session.scalars(db.select(Payee).filter_by(is_active=True).order_by(Payee.name.asc())).all()
    categories = db.session.scalars(db.select(FinanceCategory).filter_by(is_active=True).order_by(FinanceCategory.name.asc())).all()
    countries = db.session.scalars(db.select(Country).filter_by(is_active=True).order_by(Country.name.asc())).all()
    currencies = db.session.scalars(db.select(Currency).filter_by(is_active=True).order_by(Currency.code.asc())).all()

    return render_template(
        "auth/settings.html",
        wallets=wallets,
        projects=projects,
        shopping_lists=shopping_lists,
        bins=bins,
        payees=payees,
        categories=categories,
        countries=countries,
        currencies=currencies,
    )

