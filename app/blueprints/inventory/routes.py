"""Inventory management routes (Locations, Bins, Categories, Units, Items)."""
from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import login_required
from app.blueprints.inventory import inventory_bp
from app.decorators import require_permission
from app.extensions import db
from app.models.inventory import (
    InventoryBin,
    InventoryCategory,
    InventoryItem,
    InventoryLocation,
    InventoryUnit,
)


@inventory_bp.route("", methods=["GET"])
@inventory_bp.route("/", methods=["GET"])
@require_permission("inventory", "READ")
def index():
    """Render Inventory Dashboard and Master Data overview."""
    locations = db.session.scalars(db.select(InventoryLocation).order_by(InventoryLocation.sort_order)).all()
    categories = db.session.scalars(db.select(InventoryCategory).order_by(InventoryCategory.sort_order)).all()
    units = db.session.scalars(db.select(InventoryUnit).order_by(InventoryUnit.code)).all()
    items = db.session.scalars(db.select(InventoryItem).filter_by(is_active=True).order_by(InventoryItem.name)).all()

    return render_template(
        "inventory/index.html",
        locations=locations,
        categories=categories,
        units=units,
        items=items,
    )


@inventory_bp.route("/locations/add", methods=["POST"])
@require_permission("inventory", "WRITE")
def add_location():
    """Create a new storage location (Room/Area)."""
    code = request.form.get("code", "").strip().upper()
    name = request.form.get("name", "").strip()
    icon_class = request.form.get("icon_class", "bi-house-door").strip() or "bi-house-door"

    if not code or not name:
        flash("Location code and name are required.", "warning")
        return redirect(url_for("inventory.index"))

    loc = InventoryLocation(code=code[:32], name=name[:100], icon_class=icon_class[:64])
    db.session.add(loc)
    db.session.flush()

    # Automatically create a default bin for the location
    default_bin = InventoryBin(location_id=loc.id, name="General")
    db.session.add(default_bin)
    db.session.commit()

    flash(f"Created location '{loc.name}' with default storage bin.", "success")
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

    bin_obj = InventoryBin(location_id=location_id, name=name[:100])
    db.session.add(bin_obj)
    db.session.commit()

    flash(f"Created storage bin '{bin_obj.name}' in {loc.name}.", "success")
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

    cat = InventoryCategory(name=name[:100], color_code=color_code[:32])
    db.session.add(cat)
    db.session.commit()

    flash(f"Created category '{cat.name}'.", "success")
    return redirect(url_for("inventory.index"))


@inventory_bp.route("/items/add", methods=["POST"])
@require_permission("inventory", "WRITE")
def add_item():
    """Create a new catalog item (Master Data)."""
    name = request.form.get("name", "").strip()
    sku = request.form.get("sku", "").strip() or None
    category_id = request.form.get("category_id", type=int) or None
    unit_id = request.form.get("unit_id", type=int)
    default_bin_id = request.form.get("default_bin_id", type=int) or None
    min_quantity = request.form.get("min_quantity", "0.00", type=float)
    notes = request.form.get("notes", "").strip() or None

    if not name or not unit_id:
        flash("Item name and unit of measure are required.", "warning")
        return redirect(url_for("inventory.index"))

    item = InventoryItem(
        name=name[:150],
        sku=sku[:64] if sku else None,
        category_id=category_id,
        unit_id=unit_id,
        default_bin_id=default_bin_id,
        min_quantity=min_quantity,
        notes=notes,
    )
    db.session.add(item)
    db.session.commit()

    flash(f"Created catalog item '{item.name}'.", "success")
    return redirect(url_for("inventory.index"))
