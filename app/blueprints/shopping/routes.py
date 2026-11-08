"""Shopping List routes (Stores Management & Aisle Routing - v3.3.0)."""
from flask import abort, flash, redirect, render_template, request, url_for
from app.blueprints.desktop.routes import POPULAR_ICONS
from app.blueprints.shopping import shopping_bp
from app.decorators import require_permission
from app.extensions import db
from app.models.inventory import (
    InventoryBin,
    InventoryCategory,
    InventoryItem,
    InventoryUnit,
)
from app.models.shopping import Country, Currency, Store, StoreCategory
from app.services.shopping_service import (
    ShoppingServiceError,
    create_store,
    remove_store_category,
    set_store_category_order,
    create_catalog_item,
)


@shopping_bp.route("", methods=["GET"])
@shopping_bp.route("/", methods=["GET"])
@require_permission("shopping", "READ")
def index():
    """Render Stores Management & Aisle Routing dashboard."""
    stores = db.session.scalars(
        db.select(Store).order_by(Store.name.asc())
    ).all()
    countries = db.session.scalars(
        db.select(Country).filter_by(is_active=True).order_by(Country.name.asc())
    ).all()
    currencies = db.session.scalars(
        db.select(Currency).filter_by(is_active=True).order_by(Currency.code.asc())
    ).all()
    categories = db.session.scalars(
        db.select(InventoryCategory).order_by(InventoryCategory.name.asc())
    ).all()

    return render_template(
        "shopping/stores.html",
        stores=stores,
        countries=countries,
        currencies=currencies,
        categories=categories,
        popular_icons=POPULAR_ICONS,
    )


@shopping_bp.route("/stores/add", methods=["POST"])
@require_permission("shopping", "WRITE")
def add_store():
    """Create a new store linked to a country and currency."""
    try:
        code = request.form.get("code", "")
        name = request.form.get("name", "")
        country_code = request.form.get("country_code", "")
        currency_code = request.form.get("currency_code", "") or None
        city_or_address = request.form.get("city_or_address", "")
        color_code = request.form.get("color_code", "#0d6efd")
        icon_class = request.form.get("icon_class", "bi-shop")

        store = create_store(
            code=code,
            name=name,
            country_code=country_code,
            currency_code=currency_code,
            city_or_address=city_or_address,
            color_code=color_code,
            icon_class=icon_class,
        )
        flash(f"Store '{store.name}' ({store.code}) created successfully.", "success")
    except (ShoppingServiceError, ValueError) as exc:
        flash(f"Could not create store: {exc}", "danger")

    return redirect(url_for("shopping.index"))


@shopping_bp.route("/stores/<int:store_id>/aisle/save", methods=["POST"])
@require_permission("shopping", "WRITE")
def save_store_aisle(store_id: int):
    """Add or update an aisle routing order for a category in a store."""
    store = db.session.get(Store, store_id)
    if store is None:
        abort(404)

    try:
        category_id = request.form.get("category_id", type=int)
        aisle_order = request.form.get("aisle_order", 100, type=int)
        aisle_label = request.form.get("aisle_label", "").strip() or None

        if not category_id:
            raise ShoppingServiceError("Product category is required.")

        set_store_category_order(
            store_id=store_id,
            category_id=category_id,
            aisle_order=aisle_order,
            aisle_label=aisle_label,
        )
        flash("Store aisle routing updated.", "success")
    except (ShoppingServiceError, ValueError) as exc:
        flash(f"Could not update aisle routing: {exc}", "danger")

    return redirect(url_for("shopping.index"))


@shopping_bp.route("/stores/<int:store_id>/aisle/<int:category_id>/remove", methods=["POST"])
@require_permission("shopping", "WRITE")
def remove_store_aisle(store_id: int, category_id: int):
    """Remove a category mapping from a store's routing plan."""
    store = db.session.get(Store, store_id)
    if store is None:
        abort(404)

    try:
        remove_store_category(store_id, category_id)
        flash("Category removed from store aisle routing.", "info")
    except ShoppingServiceError as exc:
        flash(f"Could not remove mapping: {exc}", "danger")

    return redirect(url_for("shopping.index"))

@shopping_bp.route("/catalog", methods=["GET"])
@require_permission("shopping", "READ")
def catalog():
    """Render Unified Item Catalog (both Stocked and Non-Stocked Shopping items)."""
    mode_filter = request.args.get("mode", "").strip().lower()
    stmt = db.select(InventoryItem).filter_by(is_active=True).order_by(InventoryItem.name.asc())
    if mode_filter == "stocked":
        stmt = stmt.filter_by(is_stocked=True)
    elif mode_filter == "non_stocked":
        stmt = stmt.filter_by(is_stocked=False)

    items = db.session.scalars(stmt).all()
    categories = db.session.scalars(
        db.select(InventoryCategory).order_by(InventoryCategory.name.asc())
    ).all()
    units = db.session.scalars(
        db.select(InventoryUnit).order_by(InventoryUnit.code.asc())
    ).all()
    bins = db.session.scalars(
        db.select(InventoryBin).filter_by(is_active=True).order_by(InventoryBin.name.asc())
    ).all()

    return render_template(
        "shopping/catalog.html",
        items=items,
        categories=categories,
        units=units,
        bins=bins,
        selected_mode=mode_filter,
    )


@shopping_bp.route("/catalog/add", methods=["POST"])
@require_permission("shopping", "WRITE")
def add_catalog_item_route():
    """Create a new item in the unified catalog from the Shopping module."""
    try:
        name = request.form.get("name", "")
        unit_id = request.form.get("unit_id", type=int)
        category_id = request.form.get("category_id", type=int) or None
        is_stocked = str(request.form.get("is_stocked", "0")).lower() in ("1", "true", "on", "yes")
        sku = request.form.get("sku", "") or None
        default_bin_id = request.form.get("default_bin_id", type=int) or None
        min_quantity = request.form.get("min_quantity", "0") or 0
        notes = request.form.get("notes", "") or None

        item = create_catalog_item(
            name=name,
            unit_id=unit_id,
            category_id=category_id,
            is_stocked=is_stocked,
            sku=sku,
            default_bin_id=default_bin_id,
            min_quantity=min_quantity,
            notes=notes,
        )
        mode_str = "Stocked" if item.is_stocked else "Shopping-Only"
        flash(f"Added '{item.name}' ({mode_str}) to unified catalog.", "success")
    except (ShoppingServiceError, ValueError) as exc:
        flash(f"Could not create catalog item: {exc}", "danger")

    return redirect(url_for("shopping.catalog"))
