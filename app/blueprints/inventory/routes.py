from datetime import date, datetime, timedelta
from decimal import Decimal
from flask import abort, flash, redirect, render_template, request, url_for
from flask_babel import gettext as _
from app.blueprints.inventory import inventory_bp
from app.decorators import require_permission
from app.extensions import db
from app.models.inventory import (
    InventoryBatch,
    InventoryBin,
    InventoryCategory,
    InventoryItem,
    InventoryLocation,
    InventoryTransaction,
    InventoryUnit,
    InventoryStocktake,
    InventoryStocktakeLine,
)
from app.services.inventory_service import (
    InventoryServiceError,
    adjust_stock,
    complete_stocktake,
    edit_batch,
    get_bin_book_batches,
    get_bin_book_quantities,
    get_expiring_batches,
    get_expiry_alert_days,
    get_item_stock_totals,
    get_low_stock_alerts,
    issue_stock,
    receive_stock,
    record_stocktake_line,
    remove_stocktake_line,
    split_batch,
    start_or_get_open_stocktake,
    transfer_stock,
)
from app.services.finance_service import sync_inventory_categories_to_finance
from app.models.finance import FinanceCategory


@inventory_bp.route("", methods=["GET"])
@inventory_bp.route("/", methods=["GET"])
@require_permission("inventory", "READ")
def index():
    """Render Inventory Master Data overview (shows both stocked and shopping-only catalog items)."""
    locations = db.session.scalars(
        db.select(InventoryLocation).order_by(
            InventoryLocation.sort_order.asc(), InventoryLocation.name.asc()
        )
    ).all()
    categories = db.session.scalars(
        db.select(InventoryCategory).order_by(
            InventoryCategory.sort_order.asc(), InventoryCategory.name.asc()
        )
    ).all()
    units = db.session.scalars(
        db.select(InventoryUnit).order_by(InventoryUnit.code.asc())
    ).all()
    items = db.session.scalars(
        db.select(InventoryItem)
        .filter_by(is_active=True)
        .order_by(InventoryItem.name.asc())
    ).all()
    stock_totals = get_item_stock_totals()

    return render_template(
        "inventory/index.html",
        locations=locations,
        categories=categories,
        units=units,
        items=items,
        stock_totals=stock_totals,
    )


@inventory_bp.route("/locations/add", methods=["POST"])
@require_permission("inventory", "WRITE")
def add_location():
    """Create a new storage location (Room/Area) with a default bin."""
    code = request.form.get("code", "").strip().upper()
    name = request.form.get("name", "").strip()
    icon_class = request.form.get("icon_class", "bi-house-door").strip() or "bi-house-door"

    if not code or not name:
        flash(_("Location code and name are required."), "warning")
        return redirect(url_for("inventory.index"))

    existing = db.session.scalar(
        db.select(InventoryLocation).filter(
            (InventoryLocation.code == code) | (InventoryLocation.name == name)
        )
    )
    if existing:
        flash(_("A location with this code or name already exists."), "danger")
        return redirect(url_for("inventory.index"))

    loc = InventoryLocation(code=code[:32], name=name[:100], icon_class=icon_class[:64])
    db.session.add(loc)
    db.session.flush()

    default_bin = InventoryBin(location_id=loc.id, name="General")
    db.session.add(default_bin)
    db.session.commit()

    flash(_("Created location '%(name)s' with default storage bin.", name=loc.name), "success")
    return redirect(url_for("inventory.index"))


@inventory_bp.route("/locations/<int:loc_id>/edit", methods=["POST"])
@require_permission("inventory", "WRITE")
def edit_location(loc_id: int):
    """Edit an existing storage location's name and icon."""
    loc = db.session.get(InventoryLocation, loc_id)
    if loc is None:
        abort(404)

    name = request.form.get("name", "").strip()
    icon_class = request.form.get("icon_class", loc.icon_class).strip() or "bi-house-door"

    if not name:
        flash(_("Location name is required."), "warning")
        return redirect(url_for("inventory.index"))

    existing = db.session.scalar(
        db.select(InventoryLocation).filter(
            InventoryLocation.name == name,
            InventoryLocation.id != loc_id,
        )
    )
    if existing:
        flash(_("Another location with this name already exists."), "danger")
        return redirect(url_for("inventory.index"))

    loc.name = name[:100]
    loc.icon_class = icon_class[:64]
    db.session.commit()
    flash(_("Updated location '%(name)s'.", name=loc.name), "success")
    return redirect(url_for("inventory.index"))


@inventory_bp.route("/bins/add", methods=["POST"])
@require_permission("inventory", "WRITE")
def add_bin():
    """Create a new storage bin (shelf) inside a location."""
    location_id = request.form.get("location_id", type=int)
    name = request.form.get("name", "").strip()

    if not location_id or not name:
        flash(_("Location and bin name are required."), "warning")
        return redirect(url_for("inventory.index"))

    loc = db.session.get(InventoryLocation, location_id)
    if not loc:
        abort(404)

    existing = db.session.scalar(
        db.select(InventoryBin).filter_by(location_id=location_id, name=name)
    )
    if existing:
        flash(_("Bin '%(name)s' already exists in %(loc)s.", name=name, loc=loc.name), "danger")
        return redirect(url_for("inventory.index"))

    bin_obj = InventoryBin(location_id=location_id, name=name[:100])
    db.session.add(bin_obj)
    db.session.commit()

    flash(_("Created storage bin '%(name)s' in %(loc)s.", name=bin_obj.name, loc=loc.name), "success")
    return redirect(url_for("inventory.index"))


@inventory_bp.route("/bins/<int:bin_id>/edit", methods=["POST"])
@require_permission("inventory", "WRITE")
def edit_bin(bin_id: int):
    """Edit an existing storage bin's name and active status."""
    bin_obj = db.session.get(InventoryBin, bin_id)
    if bin_obj is None:
        abort(404)

    name = request.form.get("name", "").strip()
    is_active = str(request.form.get("is_active", "")).lower() in ("1", "true", "on", "yes")

    if not name:
        flash(_("Bin name is required."), "warning")
        return redirect(url_for("inventory.index"))

    existing = db.session.scalar(
        db.select(InventoryBin).filter(
            InventoryBin.location_id == bin_obj.location_id,
            InventoryBin.name == name,
            InventoryBin.id != bin_id,
        )
    )
    if existing:
        flash(_("Another bin named '%(name)s' already exists in this location.", name=name), "danger")
        return redirect(url_for("inventory.index"))

    bin_obj.name = name[:100]
    bin_obj.is_active = is_active
    db.session.commit()
    flash(_("Updated storage bin '%(name)s'.", name=bin_obj.name), "success")
    return redirect(url_for("inventory.index"))


@inventory_bp.route("/categories/add", methods=["POST"])
@require_permission("inventory", "WRITE")
def add_category():
    """Create a new item category."""
    name = request.form.get("name", "").strip()
    color_code = request.form.get("color_code", "#0d6efd").strip() or "#0d6efd"

    if not name:
        flash(_("Category name is required."), "warning")
        return redirect(url_for("inventory.index"))

    existing = db.session.scalar(db.select(InventoryCategory).filter_by(name=name))
    if existing:
        flash(_("Category '%(name)s' already exists.", name=name), "danger")
        return redirect(url_for("inventory.index"))

    cat = InventoryCategory(name=name[:100], color_code=color_code[:32])
    db.session.add(cat)
    db.session.commit()
    # Auto-sync to Finance
    sync_inventory_categories_to_finance()

    flash(_("Created category '%(name)s'.", name=cat.name), "success")
    return redirect(url_for("inventory.index"))


@inventory_bp.route("/categories/<int:cat_id>/edit", methods=["POST"])
@require_permission("inventory", "WRITE")
def edit_category(cat_id: int):
    """Edit an existing item category's name and color code."""
    cat = db.session.get(InventoryCategory, cat_id)
    if cat is None:
        abort(404)

    name = request.form.get("name", "").strip()
    color_code = request.form.get("color_code", cat.color_code).strip() or "#0d6efd"

    if not name:
        flash(_("Category name is required."), "warning")
        return redirect(url_for("inventory.index"))

    existing = db.session.scalar(
        db.select(InventoryCategory).filter(
            InventoryCategory.name == name,
            InventoryCategory.id != cat_id,
        )
    )
    if existing:
        flash(_("Another category named '%(name)s' already exists.", name=name), "danger")
        return redirect(url_for("inventory.index"))

    cat.name = name[:100]
    cat.color_code = color_code[:32]

    # Update linked FinanceCategory if exists
    linked_fin = db.session.scalar(db.select(FinanceCategory).filter_by(inv_category_id=cat.id))
    if linked_fin:
        linked_fin.name = cat.name
        linked_fin.color_code = cat.color_code

    db.session.commit()
    flash(_("Updated category '%(name)s'.", name=cat.name), "success")
    return redirect(url_for("inventory.index"))


@inventory_bp.route("/items/add", methods=["POST"])
@require_permission("inventory", "WRITE")
def add_item():
    """Create a new catalog item (Master Data) with is_stocked and track_expiration flags."""
    name = request.form.get("name", "").strip()
    sku = request.form.get("sku", "").strip() or None
    category_id = request.form.get("category_id", type=int) or None
    unit_id = request.form.get("unit_id", type=int)
    default_bin_id = request.form.get("default_bin_id", type=int) or None
    min_quantity = request.form.get("min_quantity", 0.0, type=float)
    notes = request.form.get("notes", "").strip() or None

    if "is_stocked" in request.form:
        is_stocked = str(request.form.get("is_stocked", "")).lower() in ("1", "true", "on", "yes")
    else:
        is_stocked = True

    track_expiration = (
        str(request.form.get("track_expiration", "")).lower() in ("1", "true", "on", "yes")
        and is_stocked
    )

    if not name or not unit_id:
        flash(_("Item name and unit of measure are required."), "warning")
        return redirect(url_for("inventory.index"))

    if sku:
        existing_sku = db.session.scalar(db.select(InventoryItem).filter_by(sku=sku))
        if existing_sku:
            flash(_("An item with SKU '%(sku)s' already exists.", sku=sku), "danger")
            return redirect(url_for("inventory.index"))

    item = InventoryItem(
        name=name[:150],
        sku=sku[:64] if sku else None,
        category_id=category_id,
        unit_id=unit_id,
        default_bin_id=default_bin_id if is_stocked else None,
        min_quantity=(min_quantity if min_quantity is not None else 0.0) if is_stocked else 0.0,
        notes=notes,
        is_stocked=is_stocked,
        track_expiration=track_expiration,
    )
    db.session.add(item)
    db.session.commit()

    mode_label = _("Stocked") if item.is_stocked else _("Shopping-Only (Non-Stocked)")
    flash(_("Created catalog item '%(name)s' [%(mode)s].", name=item.name, mode=mode_label), "success")
    return redirect(url_for("inventory.index"))


@inventory_bp.route("/items/<int:item_id>/edit", methods=["POST"])
@require_permission("inventory", "WRITE")
def edit_item(item_id: int):
    """Edit an existing catalog item's properties, unit, bin, is_stocked, and track_expiration flags."""
    item = db.session.get(InventoryItem, item_id)
    if item is None:
        abort(404)

    name = request.form.get("name", "").strip()
    sku = request.form.get("sku", "").strip() or None
    category_id = request.form.get("category_id", type=int) or None
    unit_id = request.form.get("unit_id", type=int)
    default_bin_id = request.form.get("default_bin_id", type=int) or None
    min_quantity = request.form.get("min_quantity", "0").strip()
    notes = request.form.get("notes", "").strip() or None
    is_stocked = str(request.form.get("is_stocked", "1")).lower() in ("1", "true", "on", "yes")
    track_expiration = (
        str(request.form.get("track_expiration", "")).lower() in ("1", "true", "on", "yes")
        and is_stocked
    )

    if not name or not unit_id:
        flash(_("Item name and unit of measure are required."), "warning")
        return redirect(url_for("inventory.index"))

    if sku and sku != item.sku:
        existing_sku = db.session.scalar(
            db.select(InventoryItem).filter(
                InventoryItem.sku == sku,
                InventoryItem.id != item_id,
            )
        )
        if existing_sku:
            flash(_("An item with SKU '%(sku)s' already exists.", sku=sku), "danger")
            return redirect(url_for("inventory.index"))

    item.name = name[:150]
    item.sku = sku[:64] if sku else None
    item.category_id = category_id
    item.unit_id = unit_id
    item.is_stocked = is_stocked
    item.track_expiration = track_expiration
    item.default_bin_id = default_bin_id if is_stocked else None
    item.min_quantity = Decimal(min_quantity or "0") if is_stocked else Decimal("0.000")
    item.notes = notes[:500] if notes else None

    db.session.commit()
    flash(_("Updated catalog item '%(name)s'.", name=item.name), "success")
    return redirect(url_for("inventory.index"))


@inventory_bp.route("/items/<int:item_id>/toggle-stocked", methods=["POST"])
@require_permission("inventory", "WRITE")
def toggle_item_stocked(item_id: int):
    """Toggle an item between Stocked (Inventory + Shopping) and Non-Stocked (Shopping Only)."""
    item = db.session.get(InventoryItem, item_id)
    if item is None:
        abort(404)

    item.is_stocked = not item.is_stocked
    db.session.commit()
    state_str = _("Stocked (Inventory + Shopping)") if item.is_stocked else _("Shopping-Only (Non-Stocked)")
    flash(_("Item '%(name)s' is now set to: %(state)s.", name=item.name, state=state_str), "info")
    return redirect(url_for("inventory.index"))


@inventory_bp.route("/stock", methods=["GET"])
@require_permission("inventory", "READ")
def stock_dashboard():
    """Render Stock Overview dashboard with category/expiry/location/bin filters (v9.6.1)."""
    today = date.today()
    alert_days = get_expiry_alert_days()
    cutoff = today + timedelta(days=alert_days)

    q = request.args.get("q", "").strip()
    raw_category = request.args.get("category_id", "").strip()
    location_id = request.args.get("location_id", type=int)
    bin_id = request.args.get("bin_id", type=int)
    expiry_status = request.args.get("expiry_status", "").strip().lower()

    stmt = (
        db.select(InventoryBatch)
        .join(InventoryItem, InventoryBatch.item_id == InventoryItem.id)
        .join(InventoryBin, InventoryBatch.bin_id == InventoryBin.id)
        .filter(InventoryBatch.quantity > 0)
        .order_by(
            InventoryBatch.expiration_date.asc().nullslast(),
            InventoryBatch.id.asc(),
        )
    )
    if q:
        like_q = f"%{q}%"
        stmt = stmt.filter(
            db.or_(
                InventoryItem.name.ilike(like_q),
                InventoryBatch.batch_code.ilike(like_q),
            )
        )
    if raw_category == "uncategorized":
        stmt = stmt.filter(InventoryItem.category_id.is_(None))
    elif raw_category.isdigit():
        stmt = stmt.filter(InventoryItem.category_id == int(raw_category))
    if location_id:
        stmt = stmt.filter(InventoryBin.location_id == location_id)
    if bin_id:
        stmt = stmt.filter(InventoryBatch.bin_id == bin_id)

    if expiry_status == "expired":
        stmt = stmt.filter(
            InventoryBatch.expiration_date.is_not(None),
            InventoryBatch.expiration_date < today,
        )
    elif expiry_status == "expiring_soon":
        stmt = stmt.filter(
            InventoryBatch.expiration_date.is_not(None),
            InventoryBatch.expiration_date >= today,
            InventoryBatch.expiration_date <= cutoff,
        )
    elif expiry_status == "missing_expiry":
        stmt = stmt.filter(
            InventoryItem.track_expiration.is_(True),
            InventoryBatch.expiration_date.is_(None),
        )
    elif expiry_status == "valid":
        stmt = stmt.filter(
            db.or_(
                InventoryBatch.expiration_date > cutoff,
                db.and_(
                    InventoryItem.track_expiration.is_(False),
                    InventoryBatch.expiration_date.is_(None),
                ),
            )
        )

    batches = db.session.scalars(stmt).all()
    categories = db.session.scalars(
        db.select(InventoryCategory)
        .filter_by(is_active=True)
        .order_by(InventoryCategory.name.asc())
    ).all()
    locations = db.session.scalars(
        db.select(InventoryLocation).filter_by(is_active=True).order_by(InventoryLocation.name.asc())
    ).all()
    bins = db.session.scalars(
        db.select(InventoryBin)
        .filter_by(is_active=True)
        .order_by(InventoryBin.location_id.asc(), InventoryBin.name.asc())
    ).all()
    items = db.session.scalars(
        db.select(InventoryItem)
        .filter_by(is_active=True, is_stocked=True)
        .order_by(InventoryItem.name.asc())
    ).all()

    low_stock_alerts = get_low_stock_alerts()
    expiring_batches = get_expiring_batches(days_ahead=alert_days)

    return render_template(
        "inventory/stock.html",
        batches=batches,
        categories=categories,
        locations=locations,
        bins=bins,
        items=items,
        low_stock_alerts=low_stock_alerts,
        expiring_batches=expiring_batches,
        today=today,
        alert_days=alert_days,
    )


@inventory_bp.route("/stock/receive", methods=["POST"])
@require_permission("inventory", "WRITE")
def stock_receive():
    """Process single or multi-expiry stock receipt (Bevételezés — v9.6.0)."""
    try:
        item_id = request.form.get("item_id", type=int)
        bin_id = request.form.get("bin_id", type=int)
        unit_cost = request.form.get("unit_cost", "").strip() or None
        note = (request.form.get("note") or request.form.get("notes") or "").strip() or None

        quantities = request.form.getlist("quantity")
        exp_dates = request.form.getlist("expiration_date")
        batch_codes = request.form.getlist("batch_code")

        if not item_id or not bin_id or not quantities:
            flash(_("Item, target bin, and at least one quantity are required."), "warning")
            return redirect(url_for("inventory.stock_dashboard"))

        received_rows = 0
        for idx, raw_qty in enumerate(quantities):
            qty_str = (raw_qty or "").strip()
            if not qty_str:
                continue
            exp_str = (exp_dates[idx] if idx < len(exp_dates) else "").strip()
            lot_str = (batch_codes[idx] if idx < len(batch_codes) else "").strip() or None
            exp_date = datetime.strptime(exp_str, "%Y-%m-%d").date() if exp_str else None

            receive_stock(
                item_id=item_id,
                bin_id=bin_id,
                quantity=qty_str,
                batch_code=lot_str,
                expiration_date=exp_date,
                unit_cost=unit_cost,
                note=note,
            )
            received_rows += 1

        if received_rows == 0:
            flash(_("Please enter a valid quantity."), "warning")
        elif received_rows == 1:
            flash(_("Stock received successfully."), "success")
        else:
            flash(_("Stock received successfully. (%(count)d batch rows)", count=received_rows), "success")
    except (InventoryServiceError, ValueError) as exc:
        flash(_("Error receiving stock: %(error)s", error=exc), "danger")

    return redirect(url_for("inventory.stock_dashboard"))


@inventory_bp.route("/stock/issue", methods=["POST"])
@require_permission("inventory", "WRITE")
def stock_issue():
    """Process stock issue or scrap (Kivét / Selejtezés)."""
    try:
        batch_id = request.form.get("batch_id", type=int)
        quantity = request.form.get("quantity", "").strip()
        movement_type = request.form.get("movement_type", "ISSUE").strip().upper()
        note = request.form.get("note", "").strip() or None

        if not batch_id or not quantity:
            flash(_("Batch and quantity are required."), "warning")
            return redirect(url_for("inventory.stock_dashboard"))

        issue_stock(
            batch_id=batch_id,
            quantity=quantity,
            note=note,
            movement_type=movement_type,
        )
        flash(_("Stock issued / updated successfully."), "success")
    except (InventoryServiceError, ValueError) as exc:
        flash(_("Error issuing stock: %(error)s", error=exc), "danger")

    return redirect(url_for("inventory.stock_dashboard"))


@inventory_bp.route("/stock/transfer", methods=["POST"])
@require_permission("inventory", "WRITE")
def stock_transfer():
    """Process stock transfer between bins (Áttárolás)."""
    try:
        batch_id = request.form.get("batch_id", type=int)
        target_bin_id = request.form.get("target_bin_id", type=int)
        quantity = request.form.get("quantity", "").strip()
        note = request.form.get("note", "").strip() or None

        if not batch_id or not target_bin_id or not quantity:
            flash(_("Source batch, target bin, and quantity are required."), "warning")
            return redirect(url_for("inventory.stock_dashboard"))

        transfer_stock(
            batch_id=batch_id,
            target_bin_id=target_bin_id,
            quantity=quantity,
            note=note,
        )
        flash(_("Stock transferred successfully."), "success")
    except (InventoryServiceError, ValueError) as exc:
        flash(_("Error transferring stock: %(error)s", error=exc), "danger")

    return redirect(url_for("inventory.stock_dashboard"))


@inventory_bp.route("/stock/adjust", methods=["POST"])
@require_permission("inventory", "WRITE")
def stock_adjust():
    """Process stock count adjustment (Leltári korrekció)."""
    try:
        batch_id = request.form.get("batch_id", type=int)
        new_quantity = request.form.get("new_quantity", "").strip()
        note = request.form.get("note", "").strip() or None

        if not batch_id or new_quantity == "":
            flash(_("Batch and new quantity are required."), "warning")
            return redirect(url_for("inventory.stock_dashboard"))

        adjust_stock(
            batch_id=batch_id,
            new_quantity=new_quantity,
            note=note,
        )
        flash(_("Stock quantity adjusted successfully."), "success")
    except (InventoryServiceError, ValueError) as exc:
        flash(_("Error adjusting stock: %(error)s", error=exc), "danger")

    return redirect(url_for("inventory.stock_dashboard"))

@inventory_bp.route("/stock/edit-batch", methods=["POST"])
@require_permission("inventory", "WRITE")
def stock_edit_batch():
    """Edit a batch's expiration date, LOT code, or unit cost (auto-merges identical batches)."""
    try:
        batch_id = request.form.get("batch_id", type=int)
        exp_str = request.form.get("expiration_date", "").strip()
        batch_code = request.form.get("batch_code", "").strip() or None
        unit_cost = request.form.get("unit_cost", "").strip() or None
        exp_date = date.fromisoformat(exp_str) if exp_str else None

        edit_batch(
            batch_id=batch_id,
            expiration_date=exp_date,
            batch_code=batch_code,
            unit_cost=unit_cost,
        )
        flash(_("Batch details updated successfully."), "success")
    except (InventoryServiceError, ValueError) as exc:
        flash(_("Could not update batch: %(error)s", error=exc), "danger")

    return redirect(url_for("inventory.stock_dashboard"))


@inventory_bp.route("/stock/split-batch", methods=["POST"])
@require_permission("inventory", "WRITE")
def stock_split_batch():
    """Split a portion of an existing batch into a new batch (e.g. different expiration date)."""
    try:
        batch_id = request.form.get("batch_id", type=int)
        split_qty = request.form.get("split_quantity", "").strip()
        exp_str = request.form.get("new_expiration_date", "").strip()
        new_code = request.form.get("new_batch_code", "")
        exp_date = date.fromisoformat(exp_str) if exp_str else None

        split_batch(
            batch_id=batch_id,
            split_quantity=split_qty,
            new_expiration_date=exp_date,
            new_batch_code=new_code if new_code.strip() else None,
        )
        flash(_("Batch split successfully."), "success")
    except (InventoryServiceError, ValueError) as exc:
        flash(_("Could not split batch: %(error)s", error=exc), "danger")

    return redirect(url_for("inventory.stock_dashboard"))


@inventory_bp.route("/history", methods=["GET"])
@require_permission("inventory", "READ")
def transaction_history():
    """Render searchable and filterable stock movement audit log."""
    movement_type = request.args.get("movement_type", "").strip().upper()
    item_id = request.args.get("item_id", type=int)

    stmt = db.select(InventoryTransaction).order_by(
        InventoryTransaction.created_at.desc(),
        InventoryTransaction.id.desc(),
    )
    if movement_type in {"RECEIPT", "ISSUE", "TRANSFER", "ADJUST", "SCRAP"}:
        stmt = stmt.filter_by(movement_type=movement_type)
    if item_id:
        stmt = stmt.filter_by(item_id=item_id)

    transactions = db.session.scalars(stmt.limit(200)).all()
    items = db.session.scalars(
        db.select(InventoryItem).order_by(InventoryItem.name.asc())
    ).all()

    return render_template(
        "inventory/history.html",
        transactions=transactions,
        items=items,
        selected_type=movement_type,
        selected_item_id=item_id,
    )

@inventory_bp.route("/quick-receive", methods=["POST"])
@require_permission("inventory", "WRITE")
def quick_receive_stock():
    """Quickly receive stock into the user's default storage bin."""
    from flask_login import current_user

    try:
        item_id = request.form.get("item_id", type=int)
        quantity = request.form.get("quantity", "1").strip() or "1"
        bin_id = request.form.get("bin_id", type=int) or getattr(current_user, "default_bin_id", None)

        if not item_id or not bin_id:
            raise InventoryServiceError("Item and storage bin are required.")

        is_pending = getattr(current_user, "quick_receive_pending", True)
        note_str = "Quick capture from Desktop (Pending review)" if is_pending else "Quick capture from Desktop"

        receive_stock(
            item_id=item_id,
            bin_id=bin_id,
            quantity=Decimal(str(quantity)),
            note=note_str,
        )
        flash(_("Stock received successfully."), "success")
    except Exception as exc:
        flash(_("Could not receive stock: %(error)s", error=exc), "danger")

    return redirect(request.form.get("next") or url_for("desktop.index"))

# =====================================================================
# BIN STOCKTAKE (PHYSICAL INVENTORY COUNT & RECONCILIATION — v8.6.0)
# =====================================================================
@inventory_bp.route("/stocktake", methods=["GET"])
@require_permission("inventory", "READ")
def stocktake_workspace():
    """Render the Bin Stocktake workspace grouped by (item_id, expiration_date) pairs (v9.6.0)."""
    from flask_login import current_user

    bins = db.session.scalars(
        db.select(InventoryBin)
        .filter_by(is_active=True)
        .order_by(InventoryBin.location_id.asc(), InventoryBin.name.asc())
    ).all()
    items = db.session.scalars(
        db.select(InventoryItem)
        .filter_by(is_active=True)
        .order_by(InventoryItem.name.asc())
    ).all()

    selected_bin_id = request.args.get("bin_id", type=int) or getattr(current_user, "default_bin_id", None)
    if not selected_bin_id and bins:
        selected_bin_id = bins[0].id

    selected_bin = db.session.get(InventoryBin, selected_bin_id) if selected_bin_id else None
    active_stocktake = None
    reconciliation_rows: list[dict] = []

    if selected_bin:
        active_stocktake = db.session.scalar(
            db.select(InventoryStocktake).filter_by(bin_id=selected_bin.id, status="OPEN")
        )
        book_batches = get_bin_book_batches(selected_bin.id)

        counted_lines_by_key = (
            {(ln.item_id, ln.expiration_date): ln for ln in active_stocktake.lines}
            if active_stocktake
            else {}
        )
        all_keys = sorted(
            set(book_batches.keys()) | set(counted_lines_by_key.keys()),
            key=lambda k: (
                (db.session.get(InventoryItem, k[0]).name.lower() if db.session.get(InventoryItem, k[0]) else ""),
                k[1] or date.max,
            ),
        )
        for iid, exp_date in all_keys:
            it_obj = db.session.get(InventoryItem, iid)
            if not it_obj:
                continue
            b_qty = book_batches.get((iid, exp_date), Decimal("0.00"))
            ln_obj = counted_lines_by_key.get((iid, exp_date))
            c_qty = Decimal(str(ln_obj.counted_quantity)) if ln_obj else Decimal("0.00")
            reconciliation_rows.append(
                {
                    "item": it_obj,
                    "expiration_date": exp_date,
                    "book_qty": b_qty,
                    "line": ln_obj,
                    "is_counted": ln_obj is not None,
                    "counted_qty": c_qty,
                    "delta": c_qty - b_qty,
                }
            )

    recent_stocktakes = db.session.scalars(
        db.select(InventoryStocktake)
        .order_by(InventoryStocktake.created_at.desc(), InventoryStocktake.id.desc())
        .limit(15)
    ).all()

    return render_template(
        "inventory/stocktake.html",
        bins=bins,
        items=items,
        selected_bin=selected_bin,
        active_stocktake=active_stocktake,
        reconciliation_rows=reconciliation_rows,
        recent_stocktakes=recent_stocktakes,
    )


@inventory_bp.route("/stocktake/start", methods=["POST"])
@require_permission("inventory", "WRITE")
def stocktake_start():
    """Start or resume an OPEN stocktake session for a storage bin."""
    bin_id = request.form.get("bin_id", type=int)
    note = request.form.get("note", "").strip() or None
    if not bin_id:
        flash(_("Please select a storage bin to start stocktake."), "warning")
        return redirect(url_for("inventory.stocktake_workspace"))

    try:
        st = start_or_get_open_stocktake(bin_id=bin_id, note=note)
        flash(_("Stocktake #%(id)s opened for '%(loc)s > %(bin)s'.", id=st.id, loc=st.bin.location.name, bin=st.bin.name), "success")
    except InventoryServiceError as exc:
        flash(_(str(exc)), "danger")

    return redirect(url_for("inventory.stocktake_workspace", bin_id=bin_id))


@inventory_bp.route("/stocktake/<int:stocktake_id>/line", methods=["POST"])
@require_permission("inventory", "WRITE")
def stocktake_record_line(stocktake_id: int):
    """Add or update a counted (item, expiration_date) pair in the active stocktake worksheet (v9.6.0)."""
    st = db.session.get(InventoryStocktake, stocktake_id)
    if st is None:
        abort(404)

    try:
        item_id = request.form.get("item_id", type=int)
        counted_quantity = request.form.get("counted_quantity", "0").strip()
        mode = request.form.get("mode", "set").strip().lower()
        note = request.form.get("note", "").strip() or None
        exp_str = request.form.get("expiration_date", "").strip()
        exp_date = date.fromisoformat(exp_str) if exp_str else None

        if not item_id or counted_quantity == "":
            raise InventoryServiceError("Item and counted quantity are required.")

        line = record_stocktake_line(
            stocktake_id=stocktake_id,
            item_id=item_id,
            counted_quantity=counted_quantity,
            mode=mode,
            note=note,
            expiration_date=exp_date,
        )
        exp_txt = f" [exp: {line.expiration_date}]" if line.expiration_date else ""
        flash(_("Recorded count for '%(name)s'%(exp)s: %(qty)s %(unit)s.", name=line.item.name, exp=exp_txt, qty=line.counted_quantity, unit=line.item.unit.code), "success")
    except (InventoryServiceError, ValueError) as exc:
        flash(_("Could not complete stocktake: %(error)s", error=exc), "danger")

    return redirect(url_for("inventory.stocktake_workspace", bin_id=st.bin_id))


@inventory_bp.route("/stocktake/line/<int:line_id>/delete", methods=["POST"])
@require_permission("inventory", "WRITE")
def stocktake_delete_line(line_id: int):
    """Delete a recorded count line from an OPEN stocktake."""
    line = db.session.get(InventoryStocktakeLine, line_id)
    if line is None:
        abort(404)
    bin_id = line.stocktake.bin_id
    try:
        remove_stocktake_line(line_id)
        flash(_("Removed counted line from stocktake."), "info")
    except InventoryServiceError as exc:
        flash(_(str(exc)), "danger")
    return redirect(url_for("inventory.stocktake_workspace", bin_id=bin_id))


@inventory_bp.route("/stocktake/<int:stocktake_id>/complete", methods=["POST"])
@require_permission("inventory", "WRITE")
def stocktake_complete(stocktake_id: int):
    """Complete the stocktake session and post +/- inventory adjustment transactions."""
    st = db.session.get(InventoryStocktake, stocktake_id)
    if st is None:
        abort(404)
    bin_id = st.bin_id
    try:
        summary = complete_stocktake(stocktake_id)
        flash(
            _("Stocktake #%(id)s completed! Reconciled '%(loc)s > %(bin)s' (%(plus)d surplus [+] and %(minus)d shortage [-] transactions posted).", id=stocktake_id, loc=st.bin.location.name, bin=st.bin.name, plus=summary["plus_transactions"], minus=summary["minus_transactions"]),
            "success",
        )
    except InventoryServiceError as exc:
        flash(_("Could not complete stocktake: %(error)s", error=exc), "danger")

    return redirect(url_for("inventory.stocktake_workspace", bin_id=bin_id))
