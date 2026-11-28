"""Admin & Settings routes (User management, Application registry, Permission Matrix)."""
import re
from datetime import datetime, timezone
from flask import abort, flash, redirect, render_template, request, send_file, url_for
from flask_login import current_user
from flask_babel import gettext as _
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from app.blueprints.admin import admin_bp
from app.blueprints.desktop.routes import POPULAR_ICONS, _normalize_url
from app.decorators import admin_required
from app.extensions import db
from app.models.application import Application
from app.models.permission import ACCESS_NONE, ACCESS_READ, ACCESS_WRITE, Permission
from app.models.user import User

PROTECTED_CORE_SLUGS = {"admin", "docs"}
SLUG_PATTERN = re.compile(r"[^a-z0-9-]+")


def _sanitize_slug(raw_slug: str) -> str:
    """Normalize a string into a URL-safe lowercase slug."""
    cleaned = raw_slug.strip().lower().replace("_", "-").replace(" ", "-")
    return SLUG_PATTERN.sub("", cleaned).strip("-")


def _is_truthy(val: str | None) -> bool:
    """Convert HTML form checkbox/switch values reliably to bool."""
    if val is None:
        return False
    return str(val).strip().lower() in ("1", "true", "on", "yes")


@admin_bp.route("", methods=["GET"])
@admin_bp.route("/", methods=["GET"])
@admin_required
def index():
    """Render the Admin & Settings dashboard (Users, Apps, Permission Matrix, Inventory Settings)."""
    from app.services.inventory_service import get_expiry_alert_days

    users = db.session.scalars(db.select(User).order_by(User.id.asc())).all()
    applications = db.session.scalars(
        db.select(Application).order_by(
            Application.default_sort_order.asc(), Application.name.asc()
        )
    ).all()

    all_perms = db.session.scalars(db.select(Permission)).all()
    perm_matrix: dict[tuple[int, int], int] = {
        (p.user_id, p.app_id): p.access_level for p in all_perms
    }

    return render_template(
        "admin/index.html",
        users=users,
        applications=applications,
        perm_matrix=perm_matrix,
        popular_icons=POPULAR_ICONS,
        protected_slugs=PROTECTED_CORE_SLUGS,
        expiry_alert_days=get_expiry_alert_days(),
    )


@admin_bp.route("/users/create", methods=["POST"])
@admin_required
def create_user():
    """Create a new user account."""
    username = request.form.get("username", "").strip()
    display_name = request.form.get("display_name", "").strip()
    password = request.form.get("password", "")
    is_admin = _is_truthy(request.form.get("is_admin"))
    is_active = _is_truthy(request.form.get("is_active"))

    if not username:
        flash(_("Username is required."), "warning")
        return redirect(url_for("admin.index"))

    if len(password) < 6:
        flash(_("Password must be at least 6 characters long."), "warning")
        return redirect(url_for("admin.index"))

    existing = db.session.scalar(
        db.select(User).filter(func.lower(User.username) == username.lower())
    )
    if existing is not None:
        flash(_("Username '%(username)s' is already taken.", username=username), "danger")
        return redirect(url_for("admin.index"))

    user = User(
        username=username[:64],
        display_name=(display_name or username)[:120],
        is_admin=is_admin,
        is_active=is_active,
    )
    user.set_password(password)

    try:
        db.session.add(user)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash(_("Could not create user '%(username)s' due to a database constraint.", username=username), "danger")
        return redirect(url_for("admin.index"))

    role_str = _("Admin") if user.is_admin else _("Standard")
    flash(_("%(role)s user '%(username)s' created successfully.", role=role_str, username=user.username), "success")
    return redirect(url_for("admin.index"))


@admin_bp.route("/users/<int:user_id>/edit", methods=["POST"])
@admin_required
def edit_user(user_id: int):
    """Update user profile, role, active status, and optionally reset password."""
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)

    display_name = request.form.get("display_name", "").strip()
    new_password = request.form.get("new_password", "")
    is_admin = _is_truthy(request.form.get("is_admin"))
    is_active = _is_truthy(request.form.get("is_active"))

    # Prevent the active admin from locking themselves out
    if user.id == current_user.id and (not is_admin or not is_active):
        flash(_("You cannot remove admin privileges or deactivate your own account."), "danger")
        return redirect(url_for("admin.index"))

    if display_name:
        user.display_name = display_name[:120]

    user.is_admin = is_admin
    user.is_active = is_active

    if new_password:
        if len(new_password) < 6:
            flash(_("New password must be at least 6 characters long."), "warning")
            return redirect(url_for("admin.index"))
        user.set_password(new_password)

    db.session.commit()
    flash(_("Updated user '%(username)s'.", username=user.username), "success")
    return redirect(url_for("admin.index"))


@admin_bp.route("/apps/create", methods=["POST"])
@admin_required
def create_app_entry():
    """Register a new internal application module or shared external shortcut."""
    name = request.form.get("name", "").strip()
    raw_slug = request.form.get("slug", "").strip() or name
    slug = _sanitize_slug(raw_slug)
    description = request.form.get("description", "").strip()
    app_type = request.form.get("app_type", "external").strip().lower()
    if app_type not in ("internal", "external"):
        app_type = "external"

    raw_url = request.form.get("target_url", "").strip()
    target_url = _normalize_url(raw_url) if app_type == "external" else raw_url
    icon_class = request.form.get("icon_class", "bi-app-indicator").strip() or "bi-app-indicator"
    icon_color = request.form.get("icon_color", "#0d6efd").strip() or "#0d6efd"
    default_sort_order = request.form.get("default_sort_order", 100, type=int)
    is_active = _is_truthy(request.form.get("is_active", "1"))

    if not name or not slug or not target_url:
        flash(_("Application name, valid slug, and target URL are required."), "warning")
        return redirect(url_for("admin.index"))

    existing = db.session.scalar(db.select(Application).filter_by(slug=slug))
    if existing is not None:
        flash(_("An application with slug '%(slug)s' already exists.", slug=slug), "danger")
        return redirect(url_for("admin.index"))

    app_entry = Application(
        slug=slug[:64],
        name=name[:120],
        description=description[:255] if description else None,
        app_type=app_type,
        target_url=target_url[:512],
        icon_class=icon_class[:64],
        icon_color=icon_color[:32],
        default_sort_order=default_sort_order if default_sort_order is not None else 100,
        is_active=is_active,
    )
    db.session.add(app_entry)
    db.session.commit()

    flash(_("Registered application '%(name)s' (%(slug)s).", name=app_entry.name, slug=app_entry.slug), "success")
    return redirect(url_for("admin.index"))


@admin_bp.route("/apps/<int:app_id>/edit", methods=["POST"])
@admin_required
def edit_app_entry(app_id: int):
    """Update an existing application or shared external link."""
    app_entry = db.session.get(Application, app_id)
    if app_entry is None:
        abort(404)

    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()
    app_type = request.form.get("app_type", app_entry.app_type).strip().lower()
    if app_type not in ("internal", "external"):
        app_type = app_entry.app_type

    raw_url = request.form.get("target_url", "").strip()
    target_url = _normalize_url(raw_url) if app_type == "external" else raw_url
    icon_class = request.form.get("icon_class", app_entry.icon_class).strip() or "bi-app-indicator"
    icon_color = request.form.get("icon_color", app_entry.icon_color).strip() or "#0d6efd"
    default_sort_order = request.form.get(
        "default_sort_order", app_entry.default_sort_order, type=int
    )
    is_active = _is_truthy(request.form.get("is_active"))

    if app_entry.slug == "admin" and not is_active:
        flash(_("The core Admin application cannot be deactivated."), "danger")
        return redirect(url_for("admin.index"))

    if not name or not target_url:
        flash(_("Application name and target URL cannot be empty."), "warning")
        return redirect(url_for("admin.index"))

    app_entry.name = name[:120]
    app_entry.description = description[:255] if description else None
    app_entry.app_type = app_type
    app_entry.target_url = target_url[:512]
    app_entry.icon_class = icon_class[:64]
    app_entry.icon_color = icon_color[:32]
    app_entry.default_sort_order = (
        default_sort_order if default_sort_order is not None else app_entry.default_sort_order
    )
    app_entry.is_active = is_active

    db.session.commit()
    flash(_("Updated application '%(name)s'.", name=app_entry.name), "success")
    return redirect(url_for("admin.index"))


@admin_bp.route("/apps/<int:app_id>/delete", methods=["POST"])
@admin_required
def delete_app_entry(app_id: int):
    """Delete a non-protected application or shared external link."""
    app_entry = db.session.get(Application, app_id)
    if app_entry is None:
        abort(404)

    if app_entry.slug in PROTECTED_CORE_SLUGS:
        flash(_("Core system application '%(name)s' cannot be deleted.", name=app_entry.name), "danger")
        return redirect(url_for("admin.index")), 400

    name = app_entry.name
    db.session.delete(app_entry)
    db.session.commit()
    flash(_("Deleted application '%(name)s'.", name=name), "info")
    return redirect(url_for("admin.index"))


@admin_bp.route("/permissions/update", methods=["POST"])
@admin_required
def update_permissions():
    """Bulk-update per-user, per-application RBAC access levels from the Permission Matrix."""
    users = db.session.scalars(db.select(User).filter_by(is_admin=False)).all()
    applications = db.session.scalars(db.select(Application)).all()

    existing_perms = {
        (p.user_id, p.app_id): p
        for p in db.session.scalars(db.select(Permission)).all()
    }

    valid_levels = {ACCESS_NONE, ACCESS_READ, ACCESS_WRITE}

    for user in users:
        for app_item in applications:
            field_name = f"perm_{user.id}_{app_item.id}"
            if field_name not in request.form:
                continue

            raw_level = request.form.get(field_name, "0", type=int)
            level = raw_level if raw_level in valid_levels else ACCESS_NONE
            key = (user.id, app_item.id)

            if key in existing_perms:
                existing_perms[key].access_level = level
            elif level > ACCESS_NONE:
                db.session.add(
                    Permission(
                        user_id=user.id,
                        app_id=app_item.id,
                        access_level=level,
                    )
                )

    db.session.commit()
    flash(_("Permission matrix updated successfully."), "success")
    return redirect(url_for("admin.index"))

@admin_bp.route("/settings/inventory", methods=["POST"])
@admin_required
def update_inventory_settings():
    """Update global inventory settings such as expiry_alert_days (v9.6.0)."""
    from app.services.inventory_service import set_expiry_alert_days

    days = request.form.get("expiry_alert_days", type=int)
    if days is None or days < 0:
        flash("Please enter a valid non-negative number of days.", "warning")
        return redirect(url_for("admin.index"))

    saved = set_expiry_alert_days(days)
    flash(_("Global expiration alert lead window updated to %(days)d days.", days=saved), "success")
    return redirect(url_for("admin.index"))

# =========================================================================
# BACKUP & RESTORE MANAGER (v9.9.0)
# =========================================================================


@admin_bp.route("/backups", methods=["GET"])
@admin_required
def backups():
    """Render the Backup & Restore Manager admin subpage."""
    from app.services.backup_service import (
        cleanup_stale_staged_backups,
        get_backup_overview,
        get_staged_preview,
    )

    cleanup_stale_staged_backups()
    overview = get_backup_overview()
    stage_token = (request.args.get("stage") or "").strip()
    staged_preview = get_staged_preview(stage_token) if stage_token else None

    return render_template(
        "admin/backups.html",
        overview=overview,
        staged_preview=staged_preview,
    )


@admin_bp.route("/backups/export", methods=["POST"])
@admin_required
def backups_export():
    """Generate and stream a selective CSV + file-bundle ZIP backup archive."""
    from app.services.backup_service import BackupServiceError, build_backup_zip

    selected_tables = request.form.getlist("tables")
    selected_bundles = request.form.getlist("bundles")
    headers_only = _is_truthy(request.form.get("headers_only"))

    try:
        zip_buf, _manifest = build_backup_zip(
            selected_tables=selected_tables,
            selected_bundles=selected_bundles,
            headers_only=headers_only,
        )
    except BackupServiceError as exc:
        flash(_("Export failed: %(error)s", error=exc), "danger")
        return redirect(url_for("admin.backups"))

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    prefix = "family-app_csv_templates" if headers_only else "family-app_backup"
    return send_file(
        zip_buf,
        mimetype="application/zip",
        as_attachment=True,
        download_name=f"{prefix}_{ts}.zip",
    )


@admin_bp.route("/backups/import/preview", methods=["POST"])
@admin_required
def backups_import_preview():
    """Stage an uploaded ZIP archive and redirect to its dry-run inspection preview."""
    from app.services.backup_service import BackupServiceError, stage_uploaded_backup_zip

    file_obj = request.files.get("backup_zip")
    try:
        preview = stage_uploaded_backup_zip(file_obj)
        return redirect(url_for("admin.backups", stage=preview["token"]))
    except BackupServiceError as exc:
        flash(_("Backup inspection failed: %(error)s", error=exc), "danger")
        return redirect(url_for("admin.backups"))


@admin_bp.route("/backups/import/execute", methods=["POST"])
@admin_required
def backups_import_execute():
    """Execute a previously staged backup import in Merge or Replace mode."""
    from app.services.backup_service import BackupServiceError, execute_staged_import

    token = (request.form.get("token") or "").strip()
    mode = (request.form.get("mode") or "merge").strip().lower()
    selected_tables = request.form.getlist("tables")
    selected_bundles = request.form.getlist("bundles")
    overwrite_files = _is_truthy(request.form.get("overwrite_files"))
    confirm_replace_users = _is_truthy(request.form.get("confirm_replace_users"))

    try:
        summary = execute_staged_import(
            token=token,
            mode=mode,
            selected_tables=selected_tables,
            selected_bundles=selected_bundles,
            overwrite_files=overwrite_files,
            confirm_replace_users=confirm_replace_users,
        )
        flash(
            _(
                "Import complete (%(mode)s): %(tables)d table(s), %(ins)d inserted, %(upd)d updated, %(files)d file(s) restored.",
                mode=summary["mode"].upper(),
                tables=summary["tables_processed"],
                ins=summary["rows_inserted"],
                upd=summary["rows_updated"],
                files=summary["files_restored"],
            ),
            "success",
        )
        return redirect(url_for("admin.backups"))
    except BackupServiceError as exc:
        flash(_("Import failed: %(error)s", error=exc), "danger")
        return redirect(url_for("admin.backups", stage=token))


@admin_bp.route("/backups/import/cancel", methods=["POST"])
@admin_required
def backups_import_cancel():
    """Discard a staged backup ZIP archive."""
    from app.services.backup_service import discard_staged_backup

    token = (request.form.get("token") or "").strip()
    discard_staged_backup(token)
    flash(_("Staged backup import cancelled."), "info")
    return redirect(url_for("admin.backups"))
