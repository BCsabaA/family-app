"""Inventory management routes (Master Data, Stock Movements, Alerts, Edit Endpoints, and Audit History)."""
from datetime import date, datetime
from decimal import Decimal
from flask import abort, flash, redirect, render_template, request, url_for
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
    get_expiring_batches,
    get_item_stock_totals,
    get_low_stock_alerts,
    issue_stock,
    receive_stock,
    transfer_stock,
    complete_stocktake,
    get_bin_book_quantities,
    record_stocktake_line,
    remove_stocktake_line,
    start_or_get_open_stocktake,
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
        flash("Location code and name are required.", "warning")
        return redirect(url_for("inventory.index"))

    existing = db.session.scalar(
        db.select(InventoryLocation).filter(
            (InventoryLocation.code == code) | (InventoryLocation.name == name)
        )
    )
    if existing:
        flash("A location with this code or name already exists.", "danger")
        return redirect(url_for("inventory.index"))

    loc = InventoryLocation(code=code[:32], name=name[:100], icon_class=icon_class[:64])
    db.session.add(loc)
    db.session.flush()

    default_bin = InventoryBin(location_id=loc.id, name="General")
    db.session.add(default_bin)
    db.session.commit()

    flash(f"Created location '{loc.name}' with default storage bin.", "success")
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
        flash("Location name is required.", "warning")
        return redirect(url_for("inventory.index"))

    existing = db.session.scalar(
        db.select(InventoryLocation).filter(
            InventoryLocation.name == name,
            InventoryLocation.id != loc_id,
        )
    )
    if existing:
        flash("Another location with this name already exists.", "danger")
        return redirect(url_for("inventory.index"))

    loc.name = name[:100]
    loc.icon_class = icon_class[:64]
    db.session.commit()
    flash(f"Updated location '{loc.name}'.", "success")
    return redirect(url_for("inventory.index"))


@inventory_bp.route("/bins/add", methods=["POST"])
@require_permission("inventory", "WRITE")
def add_bin():
    """Create a new storage bin (shelf) inside a location."""
    location_id = request.form.get("location_id", type=int)
    name = request.form.get("name", "").strip()

    if not location_id or not name:
        flash("Location and bin name are required.", "warning")
        return redirect(url_for("inventory.index"))

    loc = db.session.get(InventoryLocation, location_id)
    if not loc:
        abort(404)

    existing = db.session.scalar(
        db.select(InventoryBin).filter_by(location_id=location_id, name=name)
    )
    if existing:
        flash(f"Bin '{name}' already exists in {loc.name}.", "danger")
        return redirect(url_for("inventory.index"))

    bin_obj = InventoryBin(location_id=location_id, name=name[:100])
    db.session.add(bin_obj)
    db.session.commit()

    flash(f"Created storage bin '{bin_obj.name}' in {loc.name}.", "success")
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
        flash("Bin name is required.", "warning")
        return redirect(url_for("inventory.index"))

    existing = db.session.scalar(
        db.select(InventoryBin).filter(
            InventoryBin.location_id == bin_obj.location_id,
            InventoryBin.name == name,
            InventoryBin.id != bin_id,
        )
    )
    if existing:
        flash(f"Another bin named '{name}' already exists in this location.", "danger")
        return redirect(url_for("inventory.index"))

    bin_obj.name = name[:100]
    bin_obj.is_active = is_active
    db.session.commit()
    flash(f"Updated storage bin '{bin_obj.name}'.", "success")
    return redirect(url_for("inventory.index"))


@inventory_bp.route("/categories/add", methods=["POST"])
@require_permission("inventory", "WRITE")
def add_category():
    """Create a new item category."""
    name = request.form.get("name", "").strip()
    color_code = request.form.get("color_code", "#0d6efd").strip() or "#0d6efd"

    if not name:
        flash("Category name is required.", "warning")
        return redirect(url_for("inventory.index"))

    existing = db.session.scalar(db.select(InventoryCategory).filter_by(name=name))
    if existing:
        flash(f"Category '{name}' already exists.", "danger")
        return redirect(url_for("inventory.index"))

    cat = InventoryCategory(name=name[:100], color_code=color_code[:32])
    db.session.add(cat)
    db.session.commit()
    # Auto-sync to Finance
    sync_inventory_categories_to_finance()

    flash(f"Created category '{cat.name}'.", "success")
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
        flash("Category name is required.", "warning")
        return redirect(url_for("inventory.index"))

    existing = db.session.scalar(
        db.select(InventoryCategory).filter(
            InventoryCategory.name == name,
            InventoryCategory.id != cat_id,
        )
    )
    if existing:
        flash(f"Another category named '{name}' already exists.", "danger")
        return redirect(url_for("inventory.index"))

    cat.name = name[:100]
    cat.color_code = color_code[:32]

    # Update linked FinanceCategory if exists
    linked_fin = db.session.scalar(db.select(FinanceCategory).filter_by(inv_category_id=cat.id))
    if linked_fin:
        linked_fin.name = cat.name
        linked_fin.color_code = cat.color_code

    db.session.commit()
    flash(f"Updated category '{cat.name}'.", "success")
    return redirect(url_for("inventory.index"))


@inventory_bp.route("/items/add", methods=["POST"])
@require_permission("inventory", "WRITE")
def add_item():
    """Create a new catalog item (Master Data) with is_stocked flag."""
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

    if not name or not unit_id:
        flash("Item name and unit of measure are required.", "warning")
        return redirect(url_for("inventory.index"))

    if sku:
        existing_sku = db.session.scalar(db.select(InventoryItem).filter_by(sku=sku))
        if existing_sku:
            flash(f"An item with SKU '{sku}' already exists.", "danger")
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
    )
    db.session.add(item)
    db.session.commit()

    mode_label = "Stocked" if item.is_stocked else "Shopping-Only (Non-Stocked)"
    flash(f"Created catalog item '{item.name}' [{mode_label}].", "success")
    return redirect(url_for("inventory.index"))


@inventory_bp.route("/items/<int:item_id>/edit", methods=["POST"])
@require_permission("inventory", "WRITE")
def edit_item(item_id: int):
    """Edit an existing catalog item's properties, unit, bin, and is_stocked flag."""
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

    if not name or not unit_id:
        flash("Item name and unit of measure are required.", "warning")
        return redirect(url_for("inventory.index"))

    if sku and sku != item.sku:
        existing_sku = db.session.scalar(
            db.select(InventoryItem).filter(
                InventoryItem.sku == sku,
                InventoryItem.id != item_id,
            )
        )
        if existing_sku:
            flash(f"An item with SKU '{sku}' already exists.", "danger")
            return redirect(url_for("inventory.index"))

    item.name = name[:150]
    item.sku = sku[:64] if sku else None
    item.category_id = category_id
    item.unit_id = unit_id
    item.is_stocked = is_stocked
    item.default_bin_id = default_bin_id if is_stocked else None
    item.min_quantity = Decimal(min_quantity or "0") if is_stocked else Decimal("0.000")
    item.notes = notes[:500] if notes else None

    db.session.commit()
    flash(f"Updated catalog item '{item.name}'.", "success")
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
    state_str = "Stocked (Inventory + Shopping)" if item.is_stocked else "Shopping-Only (Non-Stocked)"
    flash(f"Item '{item.name}' is now set to: {state_str}.", "info")
    return redirect(url_for("inventory.index"))


@inventory_bp.route("/stock", methods=["GET"])
@require_permission("inventory", "READ")
def stock_dashboard():
    """Render Stock Overview dashboard (only stocked items are selectable for receipt)."""
    batches = db.session.scalars(
        db.select(InventoryBatch).order_by(
            InventoryBatch.expiration_date.asc().nullslast(),
            InventoryBatch.id.asc(),
        )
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
    expiring_batches = get_expiring_batches(days_ahead=14)

    return render_template(
        "inventory/stock.html",
        batches=batches,
        bins=bins,
        items=items,
        low_stock_alerts=low_stock_alerts,
        expiring_batches=expiring_batches,
        today=date.today(),
    )


@inventory_bp.route("/stock/receive", methods=["POST"])
@require_permission("inventory", "WRITE")
def stock_receive():
    """Process stock receipt (Bevételezés)."""
    try:
        item_id = request.form.get("item_id", type=int)
        bin_id = request.form.get("bin_id", type=int)
        quantity = request.form.get("quantity", "").strip()
        batch_code = request.form.get("batch_code", "").strip() or None
        exp_date_str = request.form.get("expiration_date", "").strip() or None
        unit_cost = request.form.get("unit_cost", "").strip() or None
        note = request.form.get("note", "").strip() or None

        if not item_id or not bin_id or not quantity:
            flash("Item, target bin, and quantity are required.", "warning")
            return redirect(url_for("inventory.stock_dashboard"))

        expiration_date = (
            datetime.strptime(exp_date_str, "%Y-%m-%d").date() if exp_date_str else None
        )

        receive_stock(
            item_id=item_id,
            bin_id=bin_id,
            quantity=quantity,
            batch_code=batch_code,
            expiration_date=expiration_date,
            unit_cost=unit_cost,
            note=note,
        )
        flash("Stock received successfully.", "success")
    except (InventoryServiceError, ValueError) as exc:
        flash(f"Error receiving stock: {exc}", "danger")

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
            flash("Batch and quantity are required.", "warning")
            return redirect(url_for("inventory.stock_dashboard"))

        issue_stock(
            batch_id=batch_id,
            quantity=quantity,
            note=note,
            movement_type=movement_type,
        )
        flash("Stock issued / updated successfully.", "success")
    except (InventoryServiceError, ValueError) as exc:
        flash(f"Error issuing stock: {exc}", "danger")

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
            flash("Source batch, target bin, and quantity are required.", "warning")
            return redirect(url_for("inventory.stock_dashboard"))

        transfer_stock(
            batch_id=batch_id,
            target_bin_id=target_bin_id,
            quantity=quantity,
            note=note,
        )
        flash("Stock transferred successfully.", "success")
    except (InventoryServiceError, ValueError) as exc:
        flash(f"Error transferring stock: {exc}", "danger")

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
            flash("Batch and new quantity are required.", "warning")
            return redirect(url_for("inventory.stock_dashboard"))

        adjust_stock(
            batch_id=batch_id,
            new_quantity=new_quantity,
            note=note,
        )
        flash("Stock quantity adjusted successfully.", "success")
    except (InventoryServiceError, ValueError) as exc:
        flash(f"Error adjusting stock: {exc}", "danger")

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
        flash("Stock received successfully.", "success")
    except Exception as exc:
        flash(f"Could not receive stock: {exc}", "danger")

    return redirect(request.form.get("next") or url_for("desktop.index"))

# =====================================================================
# BIN STOCKTAKE (PHYSICAL INVENTORY COUNT & RECONCILIATION — v8.6.0)
# =====================================================================
@inventory_bp.route("/stocktake", methods=["GET"])
@require_permission("inventory", "READ")
def stocktake_workspace():
    """Render the Bin Stocktake (Physical Count) workspace for a selected storage bin."""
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
    book_quantities: dict[int, Decimal] = {}
    reconciliation_rows: list[dict] = []

    if selected_bin:
        active_stocktake = db.session.scalar(
            db.select(InventoryStocktake).filter_by(bin_id=selected_bin.id, status="OPEN")
        )
        book_quantities = get_bin_book_quantities(selected_bin.id)

        counted_lines_by_item = (
            {ln.item_id: ln for ln in active_stocktake.lines}
            if active_stocktake
            else {}
        )
        all_item_ids = sorted(
            set(book_quantities.keys()) | set(counted_lines_by_item.keys()),
            key=lambda iid: (db.session.get(InventoryItem, iid).name.lower() if db.session.get(InventoryItem, iid) else ""),
        )
        for iid in all_item_ids:
            it_obj = db.session.get(InventoryItem, iid)
            if not it_obj:
                continue
            b_qty = book_quantities.get(iid, Decimal("0.00"))
            ln_obj = counted_lines_by_item.get(iid)
            c_qty = Decimal(str(ln_obj.counted_quantity)) if ln_obj else Decimal("0.00")
            reconciliation_rows.append(
                {
                    "item": it_obj,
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
        flash("Please select a storage bin to start stocktake.", "warning")
        return redirect(url_for("inventory.stocktake_workspace"))

    try:
        st = start_or_get_open_stocktake(bin_id=bin_id, note=note)
        flash(f"Stocktake #{st.id} opened for '{st.bin.location.name} > {st.bin.name}'.", "success")
    except InventoryServiceError as exc:
        flash(str(exc), "danger")

    return redirect(url_for("inventory.stocktake_workspace", bin_id=bin_id))


@inventory_bp.route("/stocktake/<int:stocktake_id>/line", methods=["POST"])
@require_permission("inventory", "WRITE")
def stocktake_record_line(stocktake_id: int):
    """Add or update a counted item in the active stocktake worksheet."""
    st = db.session.get(InventoryStocktake, stocktake_id)
    if st is None:
        abort(404)

    try:
        item_id = request.form.get("item_id", type=int)
        counted_quantity = request.form.get("counted_quantity", "0").strip()
        mode = request.form.get("mode", "set").strip().lower()
        note = request.form.get("note", "").strip() or None

        if not item_id or counted_quantity == "":
            raise InventoryServiceError("Item and counted quantity are required.")

        line = record_stocktake_line(
            stocktake_id=stocktake_id,
            item_id=item_id,
            counted_quantity=counted_quantity,
            mode=mode,
            note=note,
        )
        flash(f"Recorded count for '{line.item.name}': {line.counted_quantity} {line.item.unit.code}.", "success")
    except (InventoryServiceError, ValueError) as exc:
        flash(f"Could not record count: {exc}", "danger")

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
        flash("Removed counted line from stocktake.", "info")
    except InventoryServiceError as exc:
        flash(str(exc), "danger")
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
            f"Stocktake #{stocktake_id} completed! Reconciled '{st.bin.location.name} > {st.bin.name}' "
            f"({summary['plus_transactions']} surplus [+] and {summary['minus_transactions']} shortage [-] transactions posted).",
            "success",
        )
    except InventoryServiceError as exc:
        flash(f"Could not complete stocktake: {exc}", "danger")

    return redirect(url_for("inventory.stocktake_workspace", bin_id=bin_id))
