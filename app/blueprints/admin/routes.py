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

# =========================================================================
# BANK STATEMENT IMPORT ENGINE & RECONCILIATION (CSV / XLSX — v10.6.0)
# =========================================================================


@admin_bp.route("/bank-imports", methods=["GET"])
@admin_required
def bank_imports():
    """Render the generalized Bank Statement Import & Reconciliation workspace."""
    import json
    from app.models.finance import BankImportBatch, BankImportProfile, Payee, PayeeAlias, Wallet, FinanceCategory
    from app.services.bank_import_service import (
        cleanup_stale_staged_imports,
        get_staged_bank_import,
    )

    cleanup_stale_staged_imports()
    stage_token = (request.args.get("stage") or "").strip()
    staged = get_staged_bank_import(stage_token) if stage_token else None

    profiles = db.session.scalars(
        db.select(BankImportProfile).order_by(BankImportProfile.name.asc())
    ).all()
    profiles_json = {
        str(p.id): {
            "id": p.id,
            "name": p.name,
            "default_wallet_id": p.default_wallet_id,
            "file_encoding": p.file_encoding,
            "csv_delimiter": p.csv_delimiter,
            "skip_rows": p.skip_rows,
            "sheet_name": p.sheet_name or "",
            "date_format": p.date_format,
            "amount_mode": p.amount_mode,
            "invert_sign": bool(p.invert_sign),
            "match_window_days": p.match_window_days if p.match_window_days is not None else 4,
            "mapping": json.loads(p.column_mapping_json or "{}"),
        }
        for p in profiles
    }

    wallets = db.session.scalars(
        db.select(Wallet).filter_by(is_active=True).order_by(Wallet.name.asc())
    ).all()
    batches = db.session.scalars(
        db.select(BankImportBatch).order_by(BankImportBatch.created_at.desc(), BankImportBatch.id.desc()).limit(50)
    ).all()
    payees = db.session.scalars(
        db.select(Payee).filter_by(is_active=True).order_by(Payee.name.asc())
    ).all()
    payee_aliases = db.session.scalars(
        db.select(PayeeAlias).order_by(PayeeAlias.alias_name.asc())
    ).all()
    fin_categories = db.session.scalars(
        db.select(FinanceCategory).filter_by(is_active=True).order_by(FinanceCategory.name.asc())
    ).all()


    return render_template(
        "admin/bank_imports.html",
        staged=staged,
        profiles=profiles,
        profiles_json=profiles_json,
        wallets=wallets,
        batches=batches,
        payees=payees,
        payee_aliases=payee_aliases,
        fin_categories=fin_categories,
    )


@admin_bp.route("/bank-imports/upload", methods=["POST"])
@admin_required
def bank_imports_upload():
    """Stage an uploaded CSV or XLSX bank statement starting from the specified 1-based header row."""
    from app.services.bank_import_service import BankImportError, stage_uploaded_bank_file

    file_obj = request.files.get("bank_file")
    profile_id = request.form.get("profile_id", type=int) or None
    raw_header_row = (request.form.get("header_row") or "").strip()
    header_row = int(raw_header_row) if raw_header_row.isdigit() and int(raw_header_row) >= 1 else None
    try:
        meta = stage_uploaded_bank_file(file_obj, header_row=header_row, profile_id=profile_id)
        used_header_row = int((meta.get("config") or {}).get("skip_rows", 0)) + 1
        flash(
            _(
                "File '%(name)s' loaded from header row %(row)d (%(rows)d data rows detected). Map columns below.",
                name=meta["original_filename"],
                row=used_header_row,
                rows=meta["total_data_rows"],
            ),
            "info",
        )
        return redirect(url_for("admin.bank_imports", stage=meta["token"]))
    except BankImportError as exc:
        flash(_("Bank file upload failed: %(error)s", error=exc), "danger")
        return redirect(url_for("admin.bank_imports"))


@admin_bp.route("/bank-imports/reload-headers", methods=["POST"])
@admin_required
def bank_imports_reload_headers():
    """Re-read column headers from the staged file after changing header row, Excel sheet, delimiter, or encoding."""
    from app.services.bank_import_service import (
        DEFAULT_MATCH_WINDOW_DAYS,
        LOGICAL_FIELDS,
        BankImportError,
        reload_staged_bank_headers,
    )

    token = (request.form.get("token") or "").strip()
    try:
        if request.form.get("header_row") not in (None, ""):
            skip_rows = max(0, (request.form.get("header_row", 1, type=int) or 1) - 1)
        else:
            skip_rows = max(0, request.form.get("skip_rows", 0, type=int) or 0)

        csv_delimiter = request.form.get("csv_delimiter") or "auto"
        if csv_delimiter == "tab":
            csv_delimiter = "\t"

        mapping = {field: (request.form.get(f"map_{field}") or "").strip() for field in LOGICAL_FIELDS}
        match_window_days = request.form.get("match_window_days", DEFAULT_MATCH_WINDOW_DAYS, type=int)
        if match_window_days is None:
            match_window_days = DEFAULT_MATCH_WINDOW_DAYS

        meta = reload_staged_bank_headers(
            token,
            file_encoding=(request.form.get("file_encoding") or "auto").strip(),
            csv_delimiter=csv_delimiter,
            skip_rows=skip_rows,
            sheet_name=(request.form.get("sheet_name") or "").strip() or None,
            wallet_id=request.form.get("wallet_id", type=int) or None,
            profile_id=request.form.get("profile_id", type=int) or None,
            date_format=(request.form.get("date_format") or "auto").strip(),
            amount_mode=(request.form.get("amount_mode") or "signed").strip(),
            invert_sign=_is_truthy(request.form.get("invert_sign")),
            match_window_days=match_window_days,
            mapping=mapping,
        )
        flash(
            _(
                "Reloaded %(cols)d column headers from row %(row)d (%(rows)d data rows).",
                cols=len(meta["headers"]),
                row=skip_rows + 1,
                rows=meta["total_data_rows"],
            ),
            "info",
        )
    except BankImportError as exc:
        flash(_("Could not reload headers: %(error)s", error=exc), "danger")

    return redirect(url_for("admin.bank_imports", stage=token))


@admin_bp.route("/bank-imports/preview", methods=["POST"])
@admin_required
def bank_imports_preview():
    """Apply column mapping (and optionally save profile) to generate a dry-run preview with reconciliation candidates."""
    from app.services.bank_import_service import (
        DEFAULT_MATCH_WINDOW_DAYS,
        LOGICAL_FIELDS,
        BankImportError,
        preview_staged_bank_import,
        save_bank_import_profile,
    )

    token = (request.form.get("token") or "").strip()
    try:
        mapping = {field: (request.form.get(f"map_{field}") or "").strip() for field in LOGICAL_FIELDS}
        wallet_id = request.form.get("wallet_id", type=int)
        profile_id = request.form.get("profile_id", type=int) or None
        file_encoding = (request.form.get("file_encoding") or "auto").strip()
        csv_delimiter = request.form.get("csv_delimiter") or "auto"
        if csv_delimiter == "tab":
            csv_delimiter = "\t"
        if request.form.get("header_row") not in (None, ""):
            skip_rows = max(0, (request.form.get("header_row", 1, type=int) or 1) - 1)
        else:
            skip_rows = max(0, request.form.get("skip_rows", 0, type=int) or 0)
        sheet_name = (request.form.get("sheet_name") or "").strip()
        date_format = (request.form.get("date_format") or "auto").strip()
        amount_mode = (request.form.get("amount_mode") or "signed").strip()
        invert_sign = _is_truthy(request.form.get("invert_sign"))
        match_window_days = request.form.get("match_window_days", DEFAULT_MATCH_WINDOW_DAYS, type=int)
        if match_window_days is None:
            match_window_days = DEFAULT_MATCH_WINDOW_DAYS
        batch_name = (request.form.get("batch_name") or "").strip()

        save_profile_name = (request.form.get("save_profile_name") or "").strip()
        if save_profile_name:
            saved_profile = save_bank_import_profile(
                name=save_profile_name,
                default_wallet_id=wallet_id,
                file_encoding=file_encoding,
                csv_delimiter=csv_delimiter,
                skip_rows=skip_rows,
                sheet_name=sheet_name or None,
                date_format=date_format,
                amount_mode=amount_mode,
                invert_sign=invert_sign,
                match_window_days=match_window_days,
                mapping=mapping,
                profile_id=profile_id,
            )
            profile_id = saved_profile.id
            flash(_("Saved bank import profile '%(name)s'.", name=saved_profile.name), "success")

        config = {
            "profile_id": profile_id,
            "wallet_id": wallet_id,
            "batch_name": batch_name,
            "file_encoding": file_encoding,
            "csv_delimiter": csv_delimiter,
            "skip_rows": skip_rows,
            "sheet_name": sheet_name,
            "date_format": date_format,
            "amount_mode": amount_mode,
            "invert_sign": invert_sign,
            "match_window_days": match_window_days,
            "mapping": mapping,
        }
        preview_staged_bank_import(token, config)
        return redirect(url_for("admin.bank_imports", stage=token))
    except BankImportError as exc:
        flash(_("Preview failed: %(error)s", error=exc), "danger")
        return redirect(url_for("admin.bank_imports", stage=token))


@admin_bp.route("/bank-imports/execute", methods=["POST"])
@admin_required
def bank_imports_execute():
    """Execute staged bank import: create pending txns for NEW rows and apply per-row reconciliation decisions."""
    from app.services.bank_import_service import BankImportError, execute_staged_bank_import

    token = (request.form.get("token") or "").strip()
    batch_name = (request.form.get("batch_name") or "").strip()
    learn_aliases = _is_truthy(request.form.get("learn_aliases", "1"))
    approve_reconciled_pending = _is_truthy(request.form.get("approve_reconciled_pending", "1"))

    row_actions: dict[int, str] = {}
    row_overrides: dict[int, dict] = {}
    for k, v in request.form.items():
        if k.startswith("row_action_"):
            suffix = k[len("row_action_") :]
            if suffix.isdigit():
                row_actions[int(suffix)] = (v or "").strip().lower()
        elif k.startswith("row_payee_id_"):
            suffix = k[len("row_payee_id_") :]
            if suffix.isdigit():
                val = (v or "").strip()
                row_overrides.setdefault(int(suffix), {})["payee_id"] = int(val) if val.isdigit() else None
        elif k.startswith("row_payee_text_"):
            suffix = k[len("row_payee_text_") :]
            if suffix.isdigit():
                row_overrides.setdefault(int(suffix), {})["payee_text"] = (v or "").strip()
        elif k.startswith("row_category_id_"):
            suffix = k[len("row_category_id_") :]
            if suffix.isdigit():
                val = (v or "").strip()
                row_overrides.setdefault(int(suffix), {})["category_id"] = int(val) if val.isdigit() else None
        elif k.startswith("row_category_text_"):
            suffix = k[len("row_category_text_") :]
            if suffix.isdigit():
                row_overrides.setdefault(int(suffix), {})["category_text"] = (v or "").strip()

    try:
        batch = execute_staged_bank_import(
            token,
            batch_name_override=batch_name or None,
            row_actions=row_actions,
            row_overrides=row_overrides,
            learn_aliases=learn_aliases,
            approve_reconciled_pending=approve_reconciled_pending,
        )
        flash(
            _(
                "Bank import '%(name)s' complete: %(imp)d pending transaction(s) created, %(rec)d existing reconciled, %(dup)d skipped, %(np)d new pending payee(s), %(nc)d new pending category(ies).",
                name=batch.batch_name,
                imp=batch.rows_imported,
                rec=batch.rows_reconciled,
                dup=batch.rows_skipped_duplicate,
                np=batch.new_payees_count,
                nc=batch.new_categories_count,
            ),
            "success",
        )
        return redirect(url_for("admin.bank_imports"))
    except BankImportError as exc:
        flash(_("Bank import execution failed: %(error)s", error=exc), "danger")
        return redirect(url_for("admin.bank_imports", stage=token))


@admin_bp.route("/bank-imports/cancel", methods=["POST"])
@admin_required
def bank_imports_cancel():
    """Discard a staged bank statement upload."""
    from app.services.bank_import_service import discard_staged_import

    discard_staged_import((request.form.get("token") or "").strip())
    flash(_("Staged bank import cancelled."), "info")
    return redirect(url_for("admin.bank_imports"))


@admin_bp.route("/bank-imports/profiles/<int:profile_id>/delete", methods=["POST"])
@admin_required
def bank_imports_delete_profile(profile_id: int):
    """Delete a saved bank import mapping profile."""
    from app.services.bank_import_service import BankImportError, delete_bank_import_profile

    try:
        delete_bank_import_profile(profile_id)
        flash(_("Bank import profile deleted."), "info")
    except BankImportError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("admin.bank_imports"))


@admin_bp.route("/bank-imports/batches/<int:batch_id>/rollback", methods=["POST"])
@admin_required
def bank_imports_rollback_batch(batch_id: int):
    """Safe 1-click rollback: delete imported transactions and unlink (preserve) reconciled transactions."""
    from app.services.bank_import_service import BankImportError, rollback_bank_import_batch

    try:
        info = rollback_bank_import_batch(batch_id)
        flash(
            _(
                "Rolled back batch '%(name)s': %(count)d imported transaction(s) removed, %(unrec)d reconciled transaction(s) preserved & unlinked.",
                name=info["batch_name"],
                count=info["deleted_transactions"],
                unrec=info["unreconciled_transactions"],
            ),
            "warning",
        )
    except BankImportError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("admin.bank_imports"))


@admin_bp.route("/bank-imports/aliases/add", methods=["POST"])
@admin_required
def bank_imports_add_alias():
    """Manually register a bank payee alias mapping."""
    from app.services.bank_import_service import BankImportError, upsert_payee_alias

    alias_name = (request.form.get("alias_name") or "").strip()
    payee_id = request.form.get("payee_id", type=int)
    if not alias_name or not payee_id:
        flash(_("Alias name and target payee are required."), "warning")
        return redirect(url_for("admin.bank_imports"))

    try:
        alias, _created = upsert_payee_alias(alias_name, payee_id, commit=True)
        if alias is None:
            flash(_("Alias matches the canonical payee name already."), "info")
        else:
            flash(_("Saved bank alias '%(alias)s' -> '%(payee)s'.", alias=alias.alias_name, payee=alias.payee.name), "success")
    except BankImportError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("admin.bank_imports"))


@admin_bp.route("/bank-imports/aliases/<int:alias_id>/delete", methods=["POST"])
@admin_required
def bank_imports_delete_alias(alias_id: int):
    """Delete a learned PayeeAlias mapping."""
    from app.services.bank_import_service import BankImportError, delete_payee_alias

    try:
        delete_payee_alias(alias_id)
        flash(_("Payee bank alias deleted."), "info")
    except BankImportError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("admin.bank_imports"))
