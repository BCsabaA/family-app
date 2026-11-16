"""Desktop interface routes (icons, personal bookmarks, theme personalization)."""
from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from app.blueprints.desktop import desktop_bp
from app.extensions import db
from app.decorators import get_user_access_level
from app.models.application import Application
from app.models.bookmark import UserBookmark
from app.models.permission import ACCESS_READ, ACCESS_WRITE, Permission, ACCESS_NONE
from app.models.tag import GlobalTag
from app.models.task import TaskProject
from datetime import date
from app.services.finance_service import (
    get_net_worth_by_currency,
    get_budget_performance,
    get_or_create_monthly_budget,
)
from app.models.finance import Transaction
from app.models.finance import Wallet
from app.models.shopping import ShoppingList




AVAILABLE_THEMES = {
    "default-dark": "Midnight Slate (Default)",
    "ocean-blue": "Deep Ocean",
    "emerald-forest": "Emerald Forest",
    "sunset-amber": "Sunset Dusk",
    "clean-light": "Clean Daylight",
}

POPULAR_ICONS = [
    ("bi-kanban", "Kanban / Project"),
    ("bi-tag-fill", "Tag / Label"),
    ("bi-gift-fill", "Gift / Ajándék"),
    ("bi-house-heart-fill", "Home / Family"),
    ("bi-tools", "Tools / DIY / Repair"),
    ("bi-car-front-fill", "Car / Vehicle"),
    ("bi-Lightning-charge-fill", "Urgent / Energy"),
    ("bi-calendar-event", "Calendar / Event"),
    ("bi-heart-pulse-fill", "Health / Medical"),
    ("bi-mortarboard-fill", "Education / Kids"),
    ("bi-tree-fill", "Garden / Outdoor"),
    ("bi-briefcase-fill", "Work / Office"),
    ("bi-globe", "Globe / Web"),
    ("bi-hdd-network", "Server / Homelab"),
    ("bi-newspaper", "News / Article"),
    ("bi-cart4", "Shopping / Store"),
    ("bi-box-seam", "Inventory / Box"),
    ("bi-wallet2", "Finance / Budget"),
    ("bi-check2-square", "Tasks / Checklist"),
    ("bi-play-btn-fill", "Media / Video"),
    ("bi-cloud-fill", "Cloud / Storage"),
    ("bi-camera-video", "Camera / Security"),
    ("bi-book-half", "Docs / Wiki"),
    ("bi-code-slash", "Development / Git"),
]


def _normalize_url(raw_url: str) -> str:
    """Ensure external URLs start with http:// or https:// (or / for internal paths)."""
    url = raw_url.strip()
    if not url:
        return ""
    if url.startswith(("/", "http://", "https://")):
        return url
    return f"https://{url}"


@desktop_bp.route("/", methods=["GET"])
@login_required
def index():
    """Render the authenticated user's personalized Web OS desktop."""
    active_apps = db.session.scalars(
        db.select(Application)
        .filter_by(is_active=True)
        .order_by(Application.default_sort_order.asc(), Application.name.asc())
    ).all()

    visible_apps = []
    if current_user.is_admin:
        for app_item in active_apps:
            visible_apps.append({"app": app_item, "access_level": ACCESS_WRITE})
    else:
        user_perms = {
            p.app_id: p.access_level
            for p in db.session.scalars(
                db.select(Permission).filter_by(user_id=current_user.id)
            ).all()
        }
        for app_item in active_apps:
            level = user_perms.get(app_item.id, 0)
            if level >= ACCESS_READ:
                visible_apps.append({"app": app_item, "access_level": level})

    personal_bookmarks = db.session.scalars(
        db.select(UserBookmark)
        .filter_by(user_id=current_user.id)
        .order_by(UserBookmark.sort_order.asc(), UserBookmark.name.asc())
    ).all()

    # Prepare finance widget summary if user has access
    finance_summary = None
    can_view_finance = (
        current_user.is_admin
        or get_user_access_level(current_user, "finance") != ACCESS_NONE
    )
    if can_view_finance:
        today = date.today()
        current_ym = f"{today.year}-{today.month:02d}"
        net_worth = get_net_worth_by_currency()
        budget = get_or_create_monthly_budget(current_ym)
        perf = get_budget_performance(current_ym)

        total_planned = sum(line.planned_amount for line in budget.lines)
        total_actual = sum(p["actual"] for p in perf)
        budget_pct = int(round((total_actual / total_planned) * 100)) if total_planned > 0 else 0

        pending_txns = db.session.scalar(
            db.select(db.func.count(Transaction.id)).filter_by(is_pending_review=True)
        ) or 0

        finance_summary = {
            "net_worth": net_worth,
            "total_planned": total_planned,
            "total_actual": total_actual,
            "budget_pct": budget_pct,
            "pending_txns": pending_txns,
            "current_ym": current_ym,
        }

    can_write_notes = (
        current_user.is_admin
        or get_user_access_level(current_user, "notes") >= ACCESS_WRITE
    )
    projects = db.session.scalars(
        db.select(TaskProject).filter_by(is_active=True).order_by(TaskProject.code.asc())
    ).all()
    all_tags = db.session.scalars(
        db.select(GlobalTag).filter_by(is_active=True).order_by(GlobalTag.name.asc())
    ).all()
    wallets = db.session.scalars(
        db.select(Wallet).filter_by(is_active=True).order_by(Wallet.name.asc())
    ).all()
    shopping_lists = db.session.scalars(
        db.select(ShoppingList).filter_by(status="ACTIVE").order_by(ShoppingList.name.asc())
    ).all()

    return render_template(
        "desktop/index.html",
        visible_apps=visible_apps,
        personal_bookmarks=personal_bookmarks,
        available_themes=AVAILABLE_THEMES,
        popular_icons=POPULAR_ICONS,
        finance_summary=finance_summary,
        can_write_notes=can_write_notes,
        projects=projects,
        all_tags=all_tags,
        wallets=wallets,
        shopping_lists=shopping_lists,
    )

@desktop_bp.route("/bookmarks/add", methods=["POST"])
@login_required
def add_bookmark():
    """Add a new personal external bookmark to the current user's desktop."""
    name = request.form.get("name", "").strip()
    target_url = _normalize_url(request.form.get("target_url", ""))
    icon_class = request.form.get("icon_class", "bi-globe").strip() or "bi-globe"
    icon_color = request.form.get("icon_color", "#0d6efd").strip() or "#0d6efd"
    sort_order = request.form.get("sort_order", "100", type=int) or 100

    if not name or not target_url:
        flash("Bookmark title and URL are required.", "warning")
        return redirect(url_for("desktop.index"))

    bookmark = UserBookmark(
        user_id=current_user.id,
        name=name[:120],
        target_url=target_url[:512],
        icon_class=icon_class[:64],
        icon_color=icon_color[:32],
        sort_order=sort_order,
    )
    db.session.add(bookmark)
    db.session.commit()
    flash(f"Added shortcut '{bookmark.name}' to your desktop.", "success")
    return redirect(url_for("desktop.index"))


@desktop_bp.route("/bookmarks/<int:bookmark_id>/edit", methods=["POST"])
@login_required
def edit_bookmark(bookmark_id: int):
    """Update an existing personal bookmark owned by the current user."""
    bookmark = db.session.get(UserBookmark, bookmark_id)
    if bookmark is None:
        abort(404)
    if bookmark.user_id != current_user.id:
        abort(403)

    name = request.form.get("name", "").strip()
    target_url = _normalize_url(request.form.get("target_url", ""))
    icon_class = request.form.get("icon_class", "bi-globe").strip() or "bi-globe"
    icon_color = request.form.get("icon_color", "#0d6efd").strip() or "#0d6efd"
    sort_order = request.form.get("sort_order", bookmark.sort_order, type=int)

    if not name or not target_url:
        flash("Bookmark title and URL cannot be empty.", "warning")
        return redirect(url_for("desktop.index"))

    bookmark.name = name[:120]
    bookmark.target_url = target_url[:512]
    bookmark.icon_class = icon_class[:64]
    bookmark.icon_color = icon_color[:32]
    bookmark.sort_order = sort_order if sort_order is not None else 100
    db.session.commit()
    flash(f"Updated shortcut '{bookmark.name}'.", "success")
    return redirect(url_for("desktop.index"))


@desktop_bp.route("/bookmarks/<int:bookmark_id>/delete", methods=["POST"])
@login_required
def delete_bookmark(bookmark_id: int):
    """Delete a personal bookmark owned by the current user."""
    bookmark = db.session.get(UserBookmark, bookmark_id)
    if bookmark is None:
        abort(404)
    if bookmark.user_id != current_user.id:
        abort(403)

    name = bookmark.name
    db.session.delete(bookmark)
    db.session.commit()
    flash(f"Removed shortcut '{name}'.", "info")
    return redirect(url_for("desktop.index"))


@desktop_bp.route("/theme", methods=["POST"])
@login_required
def update_theme():
    """Update the current user's desktop wallpaper/theme preference."""
    selected_theme = request.form.get("desktop_theme", "default-dark").strip()
    if selected_theme not in AVAILABLE_THEMES:
        flash("Invalid desktop theme selected.", "warning")
        return redirect(url_for("desktop.index"))

    current_user.desktop_theme = selected_theme
    db.session.commit()
    flash(f"Desktop theme changed to '{AVAILABLE_THEMES[selected_theme]}'.", "success")
    return redirect(url_for("desktop.index"))
