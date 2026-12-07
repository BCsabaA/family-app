"""Shopping List routes (Stores, Aisle Routing, Unified Catalog, and In-Store Lists Workspace - v4.0.0)."""
from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from flask_babel import gettext as _
from datetime import date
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
from app.models.shopping import (
    Country,
    Currency,
    ShoppingList,
    ShoppingListItem,
    OnlineOrder,
    Store,
)
from app.models.tag import GlobalTag
from app.services.inventory_service import get_low_stock_alerts
from app.services.shopping_service import (
    DELIVERY_TYPES,
    ONLINE_ORDER_STATUSES,
    PAYMENT_STATUSES,
    ShoppingServiceError,
    add_item_to_shopping_list,
    attach_items_to_online_order,
    checkout_cart_items,
    create_catalog_item,
    create_online_order,
    create_shopping_list,
    create_store,
    delete_online_order,
    detach_item_from_online_order,
    import_low_stock_to_list,
    query_shopping_list_items,
    receive_online_order_to_inventory,
    record_online_order_finance,
    remove_store_category,
    replace_store_aisles,
    set_online_order_status,
    set_store_category_order,
    toggle_cart_item,
    update_catalog_item,
    update_online_order,
    update_shopping_list,
    update_shopping_list_item,
    update_store,
)
from app.models.finance import FinanceCategory, Payee, Wallet
from app.services.finance_service import sync_stores_to_payees


def _redirect_back(default_endpoint: str = "shopping.lists_workspace", **kwargs):
    """Redirect to 'next' parameter if safe, otherwise to default_endpoint."""
    next_url = request.form.get("next") or request.args.get("next")
    if next_url and next_url.startswith("/"):
        return redirect(next_url)
    return redirect(url_for(default_endpoint, **kwargs))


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
        city_or_address = request.form.get("city_or_address", "")
        color_code = request.form.get("color_code", "#0d6efd")
        icon_class = request.form.get("icon_class", "bi-shop")
        country_code = request.form.get("country_code", "") or getattr(current_user, "default_country_code", "HU") or "HU"
        currency_code = request.form.get("currency_code", "") or getattr(current_user, "default_currency_code", None)

        store = create_store(
            code=code,
            name=name,
            country_code=country_code,
            currency_code=currency_code,
            city_or_address=city_or_address,
            color_code=color_code,
            icon_class=icon_class,
        )
        flash(_("Store '%(name)s' (%(code)s) created successfully.", name=store.name, code=store.code), "success")
        sync_stores_to_payees()
    except (ShoppingServiceError, ValueError) as exc:
        flash(_("Could not create store: %(error)s", error=exc), "danger")
    
    return redirect(url_for("shopping.index"))


@shopping_bp.route("/stores/<int:store_id>/edit", methods=["POST"])
@require_permission("shopping", "WRITE")
def edit_store(store_id: int):
    """Edit an existing store's details, country, currency, and active status."""
    if db.session.get(Store, store_id) is None:
        abort(404)

    try:
        name = request.form.get("name", "")
        country_code = request.form.get("country_code", "")
        currency_code = request.form.get("currency_code", "") or None
        city_or_address = request.form.get("city_or_address", "")
        color_code = request.form.get("color_code", "#0d6efd")
        icon_class = request.form.get("icon_class", "bi-shop")
        if "is_active" in request.form:
            is_active = str(request.form.get("is_active", "")).lower() in ("1", "true", "on", "yes")
        else:
            is_active = True

        tag_ids = request.form.getlist("tag_ids", type=int) if "tag_ids" in request.form else None
        inline_tags = request.form.get("inline_tags")

        store = update_store(
            store_id=store_id,
            name=name,
            country_code=country_code,
            currency_code=currency_code,
            city_or_address=city_or_address,
            color_code=color_code,
            icon_class=icon_class,
            is_active=is_active,
            tag_ids=tag_ids,
            inline_tag_names=inline_tags,
        )
        linked_payee = db.session.scalar(db.select(Payee).filter_by(store_id=store.id))
        if linked_payee:
            linked_payee.name = store.name[:120]
            db.session.commit()
        flash(_("Updated store '%(name)s'.", name=store.name), "success")
    except (ShoppingServiceError, ValueError) as exc:
        flash(_("Could not update store: %(error)s", error=exc), "danger")

    return redirect(url_for("shopping.index"))


@shopping_bp.route("/stores/<int:store_id>/aisle/save", methods=["POST"])
@require_permission("shopping", "WRITE")
def save_store_aisle(store_id: int):
    """Save store aisle routing (supports bulk ordered checkbox sequence or single category mapping)."""
    store = db.session.get(Store, store_id)
    if store is None:
        abort(404)

    try:
        # New v8.3.0 bulk ordered sequence from checkbox wizard (comma-separated IDs in exact check order)
        if "ordered_category_ids" in request.form:
            raw_seq = request.form.get("ordered_category_ids", "").strip()
            ordered_ids = [
                int(part.strip())
                for part in raw_seq.split(",")
                if part.strip().isdigit()
            ]
            replace_store_aisles(store_id=store_id, ordered_category_ids=ordered_ids)
            flash(_("Updated walk-through aisle order for '%(name)s' (%(count)d categories).", name=store.name, count=len(ordered_ids)), "success")
            return redirect(url_for("shopping.index"))

        # Legacy single-category fallback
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
        flash(_("Store aisle routing updated."), "success")
    except (ShoppingServiceError, ValueError) as exc:
        flash(_("Could not update aisle routing: %(error)s", error=exc), "danger")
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
        flash(_("Category removed from store aisle routing."), "info")
    except ShoppingServiceError as exc:
        flash(_("Could not remove mapping: %(error)s", error=exc), "danger")
    return redirect(url_for("shopping.index"))


@shopping_bp.route("/catalog", methods=["GET"])
@require_permission("shopping", "READ")
def catalog():
    """Render Unified Item Catalog (both Stocked and Non-Stocked Shopping items)."""
    mode_filter = request.args.get("mode", "").strip().lower()
    raw_cat = request.args.get("category_id", "").strip().lower()
    q = request.args.get("q", "").strip()

    stmt = db.select(InventoryItem).filter_by(is_active=True).order_by(InventoryItem.name.asc())
    if mode_filter == "stocked":
        stmt = stmt.filter_by(is_stocked=True)
    elif mode_filter == "non_stocked":
        stmt = stmt.filter_by(is_stocked=False)

    if raw_cat in ("none", "0"):
        stmt = stmt.filter(InventoryItem.category_id.is_(None))
    elif raw_cat.isdigit():
        stmt = stmt.filter(InventoryItem.category_id == int(raw_cat))

    if q:
        stmt = stmt.filter(InventoryItem.name.ilike(f"%{q}%"))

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
        selected_category=raw_cat,
        search_query=q,
    )

@shopping_bp.route("/catalog/add", methods=["POST"])
@require_permission("shopping", "WRITE")
def add_catalog_item_route():
    """Create a new item in the unified catalog (stocked or shopping-only) with optional photo upload."""
    from app.services.attachment_service import AttachmentServiceError, save_uploaded_attachment

    try:
        name = request.form.get("name", "")
        unit_id = request.form.get("unit_id", type=int)
        category_id = request.form.get("category_id", type=int) or None
        is_stocked = request.form.get("is_stocked", "0") == "1"
        track_expiration = request.form.get("track_expiration") == "1"
        sku = request.form.get("sku", "") or None
        default_bin_id = request.form.get("default_bin_id", type=int) or None
        min_quantity = request.form.get("min_stock_quantity", request.form.get("min_quantity", "0")) or 0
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
            track_expiration=track_expiration,
        )

        photo_file = request.files.get("photo")
        if photo_file and photo_file.filename:
            try:
                save_uploaded_attachment(
                    file_storage=photo_file,
                    entity_type="inventory_item",
                    entity_id=item.id,
                    display_name=f"{item.name} Photo",
                    uploaded_by_id=current_user.id,
                )
            except AttachmentServiceError as att_exc:
                flash(_("Item created, but photo upload failed: %(error)s", error=att_exc), "warning")

        mode_str = _("Stocked") if item.is_stocked else _("Shopping-Only")
        flash(_("Added '%(name)s' (%(mode)s) to the unified catalog.", name=item.name, mode=mode_str), "success")
    except (ShoppingServiceError, ValueError) as exc:
        flash(_("Could not add catalog item: %(error)s", error=exc), "danger")

    return _redirect_back("shopping.catalog")


@shopping_bp.route("/catalog/<int:item_id>/edit", methods=["POST"])
@require_permission("shopping", "WRITE")
def edit_catalog_item_route(item_id: int):
    """Update an existing catalog item's properties, stock-tracking switch, and optional photo."""
    from app.services.attachment_service import AttachmentServiceError, save_uploaded_attachment

    if db.session.get(InventoryItem, item_id) is None:
        abort(404)

    try:
        name = request.form.get("name", "")
        unit_id = request.form.get("unit_id", type=int)
        category_id = request.form.get("category_id", type=int) or None
        is_stocked = request.form.get("is_stocked", "0") == "1"
        track_expiration = request.form.get("track_expiration") == "1"
        sku = request.form.get("sku", "") or None
        default_bin_id = request.form.get("default_bin_id", type=int) or None
        min_quantity = request.form.get("min_stock_quantity", request.form.get("min_quantity", "0")) or 0
        notes = request.form.get("notes", "") or None

        item = update_catalog_item(
            item_id=item_id,
            name=name,
            unit_id=unit_id,
            category_id=category_id,
            is_stocked=is_stocked,
            sku=sku,
            default_bin_id=default_bin_id,
            min_quantity=min_quantity,
            notes=notes,
            track_expiration=track_expiration,
        )

        photo_file = request.files.get("photo")
        if photo_file and photo_file.filename:
            try:
                save_uploaded_attachment(
                    file_storage=photo_file,
                    entity_type="inventory_item",
                    entity_id=item.id,
                    display_name=f"{item.name} Photo",
                    uploaded_by_id=current_user.id,
                )
            except AttachmentServiceError as att_exc:
                flash(_("Item updated, but photo upload failed: %(error)s", error=att_exc), "warning")

        flash(_("Updated catalog item '%(name)s'.", name=item.name), "success")
    except (ShoppingServiceError, ValueError) as exc:
        flash(_("Could not update catalog item: %(error)s", error=exc), "danger")

    return _redirect_back("shopping.catalog")



# =====================================================================
# v4.0.0 — IN-STORE SHOPPING LIST WORKSPACE, LOW-STOCK SYNC & CHECKOUT
# =====================================================================

@shopping_bp.route("/lists", methods=["GET"])
@require_permission("shopping", "READ")
def lists_workspace():
    """Render interactive In-Store Shopping Lists workspace with store aisle routing and filters."""
    active_lists = db.session.scalars(
        db.select(ShoppingList)
        .filter_by(status="ACTIVE")
        .order_by(ShoppingList.id.asc())
    ).all()

    if not active_lists:
        default_list = create_shopping_list(name="General Shopping List")
        active_lists = [default_list]

    selected_list_id = request.args.get("list_id", type=int) or active_lists[0].id
    current_list = db.session.get(ShoppingList, selected_list_id) or active_lists[0]

    if "store_id" in request.args:
        raw_store = request.args.get("store_id", "").strip()
        selected_store_id = int(raw_store) if raw_store.isdigit() and int(raw_store) > 0 else None
    else:
        selected_store_id = current_list.default_store_id

    selected_store = db.session.get(Store, selected_store_id) if selected_store_id else None

    uncat_param = request.args.get("show_uncategorized", "1").strip().lower()
    show_uncategorized = uncat_param not in ("0", "false", "no", "off")

    selected_category_id = request.args.get("category_id", type=int)
    selected_tag_id = request.args.get("tag_id", type=int)

    decorated_items = query_shopping_list_items(
        list_id=current_list.id,
        store_id=selected_store_id,
        include_uncategorized=show_uncategorized,
        category_id=selected_category_id,
        tag_id=selected_tag_id,
        include_purchased=False,
    )

    in_cart_count = sum(1 for d in decorated_items if d["line"].status == "IN_CART")
    needed_count = sum(1 for d in decorated_items if d["line"].status == "NEEDED")
    cart_estimated_total = sum(
        (d["line"].planned_quantity * d["line"].unit_price)
        for d in decorated_items
        if d["line"].status == "IN_CART" and d["line"].unit_price is not None
    )

    stores = db.session.scalars(
        db.select(Store).filter_by(is_active=True).order_by(Store.name.asc())
    ).all()
    catalog_items = db.session.scalars(
        db.select(InventoryItem).filter_by(is_active=True).order_by(InventoryItem.name.asc())
    ).all()
    categories = db.session.scalars(
        db.select(InventoryCategory).order_by(InventoryCategory.name.asc())
    ).all()
    units = db.session.scalars(
        db.select(InventoryUnit).order_by(InventoryUnit.code.asc())
    ).all()
    bins = db.session.scalars(
        db.select(InventoryBin).filter_by(is_active=True).order_by(InventoryBin.name.asc())
    ).all()
    tags = db.session.scalars(
        db.select(GlobalTag).filter_by(is_active=True).order_by(GlobalTag.name.asc())
    ).all()
    wallets = db.session.scalars(
        db.select(Wallet).filter_by(is_active=True).order_by(Wallet.name.asc())
    ).all()
    low_stock_count = len(get_low_stock_alerts())
    payees = db.session.scalars(
        db.select(Payee).filter_by(is_active=True).order_by(Payee.name.asc())
    ).all()
    currencies = db.session.scalars(
        db.select(Currency).filter_by(is_active=True).order_by(Currency.code.asc())
    ).all()
    ordered_count = db.session.scalar(
        db.select(db.func.count(ShoppingListItem.id)).filter_by(
            list_id=current_list.id, status="ORDERED"
        )
    ) or 0
    active_orders_count = db.session.scalar(
        db.select(db.func.count(OnlineOrder.id)).filter(
            OnlineOrder.status.notin_(("DELIVERED", "CANCELLED"))
        )
    ) or 0

    
    return render_template(
        "shopping/lists.html",
        active_lists=active_lists,
        current_list=current_list,
        decorated_items=decorated_items,
        in_cart_count=in_cart_count,
        needed_count=needed_count,
        cart_estimated_total=cart_estimated_total,
        stores=stores,
        selected_store_id=selected_store_id,
        selected_store=selected_store,
        show_uncategorized=show_uncategorized,
        selected_category_id=selected_category_id,
        selected_tag_id=selected_tag_id,
        catalog_items=catalog_items,
        categories=categories,
        units=units,
        bins=bins,
        tags=tags,
        wallets=wallets,
        low_stock_count=low_stock_count,
        payees=payees,
        currencies=currencies,
        ordered_count=ordered_count,
        active_orders_count=active_orders_count,
        delivery_types=DELIVERY_TYPES,
        payment_statuses=PAYMENT_STATUSES,
        today=date.today().isoformat(),        
    )


@shopping_bp.route("/lists/add", methods=["POST"])
@require_permission("shopping", "WRITE")
def add_shopping_list_route():
    """Create a new named shopping list."""
    try:
        name = request.form.get("name", "")
        default_store_id = request.form.get("default_store_id", type=int) or None
        tag_ids = request.form.getlist("tag_ids", type=int)
        inline_tags = request.form.get("inline_tags", "")

        slist = create_shopping_list(
            name=name,
            default_store_id=default_store_id,
            tag_ids=tag_ids,
            inline_tag_names=inline_tags,
        )
        flash(_("Shopping list '%(name)s' created.", name=slist.name), "success")
        return redirect(url_for("shopping.lists_workspace", list_id=slist.id))
    except ShoppingServiceError as exc:
        flash(_("Could not create shopping list: %(error)s", error=exc), "danger")
        return redirect(url_for("shopping.lists_workspace"))


@shopping_bp.route("/lists/<int:list_id>/edit", methods=["POST"])
@require_permission("shopping", "WRITE")
def edit_shopping_list_route(list_id: int):
    """Edit a shopping list's name, default store, status, and global tags."""
    if db.session.get(ShoppingList, list_id) is None:
        abort(404)

    try:
        name = request.form.get("name", "")
        default_store_id = request.form.get("default_store_id", type=int) or None
        status = request.form.get("status", "ACTIVE")
        tag_ids = request.form.getlist("tag_ids", type=int)
        inline_tags = request.form.get("inline_tags", "")

        slist = update_shopping_list(
            list_id=list_id,
            name=name,
            default_store_id=default_store_id,
            status=status,
            tag_ids=tag_ids,
            inline_tag_names=inline_tags,
        )
        flash(_("Updated shopping list '%(name)s'.", name=slist.name), "success")
        return _redirect_back("shopping.lists_workspace", list_id=slist.id)
    except ShoppingServiceError as exc:
        flash(_("Could not update shopping list: %(error)s", error=exc), "danger")
        return _redirect_back("shopping.lists_workspace", list_id=list_id)


@shopping_bp.route("/lists/<int:list_id>/items/add", methods=["POST"])
@require_permission("shopping", "WRITE")
def add_list_item_route(list_id: int):
    """Add an existing catalog item (or create a new inline catalog item) onto a shopping list."""
    try:
        item_id = request.form.get("item_id", type=int)
        new_item_name = request.form.get("new_item_name", "").strip()

        if not item_id and new_item_name:
            unit_id = request.form.get("new_item_unit_id", type=int)
            cat_id = request.form.get("new_item_category_id", type=int) or None
            is_stocked = str(request.form.get("new_item_is_stocked", "0")).lower() in ("1", "true", "on", "yes")
            created_item = create_catalog_item(
                name=new_item_name,
                unit_id=unit_id,
                category_id=cat_id,
                is_stocked=is_stocked,
            )
            item_id = created_item.id

        if not item_id:
            raise ShoppingServiceError("Please select a catalog item or enter a new item name.")

        planned_quantity = request.form.get("planned_quantity", "1").strip() or "1"
        preferred_store_id = request.form.get("preferred_store_id", type=int) or None
        unit_price = request.form.get("unit_price", "").strip() or None
        note = request.form.get("note", "").strip() or None
        tag_ids = request.form.getlist("tag_ids", type=int)
        inline_tags = request.form.get("inline_tags", "")

        line = add_item_to_shopping_list(
            list_id=list_id,
            item_id=item_id,
            planned_quantity=planned_quantity,
            preferred_store_id=preferred_store_id,
            unit_price=unit_price,
            note=note,
            tag_ids=tag_ids,
            inline_tag_names=inline_tags,
        )
        flash(_("Added '%(name)s' to shopping list.", name=line.item.name), "success")
    except (ShoppingServiceError, ValueError) as exc:
        flash(_("Could not add item to list: %(error)s", error=exc), "danger")

    return _redirect_back("shopping.lists_workspace", list_id=list_id)


@shopping_bp.route("/items/<int:list_item_id>/edit", methods=["POST"])
@require_permission("shopping", "WRITE")
def edit_list_item_route(list_item_id: int):
    """Edit an existing shopping list line item (quantity, price, preferred store, note, tags)."""
    line = db.session.get(ShoppingListItem, list_item_id)
    if line is None:
        abort(404)

    try:
        planned_quantity = request.form.get("planned_quantity", "1").strip()
        preferred_store_id = request.form.get("preferred_store_id", type=int) or None
        unit_price = request.form.get("unit_price", "").strip() or None
        note = request.form.get("note", "").strip() or None
        tag_ids = request.form.getlist("tag_ids", type=int)
        inline_tags = request.form.get("inline_tags", "")

        updated = update_shopping_list_item(
            list_item_id=list_item_id,
            planned_quantity=planned_quantity,
            preferred_store_id=preferred_store_id,
            unit_price=unit_price,
            note=note,
            tag_ids=tag_ids,
            inline_tag_names=inline_tags,
        )
        flash(_("Updated '%(name)s' on shopping list.", name=updated.item.name), "success")
    except (ShoppingServiceError, ValueError) as exc:
        flash(_("Could not update list item: %(error)s", error=exc), "danger")

    return _redirect_back("shopping.lists_workspace", list_id=line.list_id)


@shopping_bp.route("/items/<int:list_item_id>/toggle", methods=["POST"])
@require_permission("shopping", "WRITE")
def toggle_list_item_route(list_item_id: int):
    """Toggle a shopping list item between NEEDED and IN_CART."""
    try:
        purchased_qty = request.form.get("purchased_quantity", "").strip() or None
        unit_price = request.form.get("unit_price", "").strip() or None
        line = toggle_cart_item(
            list_item_id=list_item_id,
            purchased_quantity=purchased_qty,
            unit_price=unit_price,
        )
        return _redirect_back("shopping.lists_workspace", list_id=line.list_id)
    except (ShoppingServiceError, ValueError) as exc:
        flash(_("Could not update cart item: %(error)s", error=exc), "danger")
        return _redirect_back("shopping.lists_workspace")


@shopping_bp.route("/items/<int:list_item_id>/delete", methods=["POST"])
@require_permission("shopping", "WRITE")
def delete_list_item_route(list_item_id: int):
    """Remove a line item from a shopping list."""
    line = db.session.get(ShoppingListItem, list_item_id)
    if line is None:
        abort(404)
    list_id = line.list_id
    db.session.delete(line)
    db.session.commit()
    flash(_("Removed item from shopping list."), "info")
    return _redirect_back("shopping.lists_workspace", list_id=list_id)


@shopping_bp.route("/lists/<int:list_id>/import-low-stock", methods=["POST"])
@require_permission("shopping", "WRITE")
def import_low_stock_route(list_id: int):
    """One-click import of all Low-Stock Inventory items onto the current shopping list."""
    try:
        imported = import_low_stock_to_list(list_id)
        flash(_("Imported/updated %(count)d low-stock item(s) onto the shopping list.", count=len(imported)), "success")
    except ShoppingServiceError as exc:
        flash(_("Could not import low-stock items: %(error)s", error=exc), "danger")

    return _redirect_back("shopping.lists_workspace", list_id=list_id)


@shopping_bp.route("/lists/<int:list_id>/checkout", methods=["POST"])
@require_permission("shopping", "WRITE")
def checkout_list_route(list_id: int):
    """Checkout all IN_CART items (receives stocked items into Inventory and optionally logs Finance expense)."""
    try:
        fallback_bin_id = request.form.get("fallback_bin_id", type=int) or None
        wallet_id = request.form.get("wallet_id", type=int) or None
        store_id = request.form.get("store_id", type=int) or None
        paid_amount = request.form.get("paid_amount", "").strip() or None
        wallet_amount = request.form.get("wallet_amount", "").strip() or None

        summary = checkout_cart_items(
            list_id=list_id,
            fallback_bin_id=fallback_bin_id,
            wallet_id=wallet_id,
            store_id=store_id,
            paid_amount=paid_amount,
            wallet_amount=wallet_amount,
        )
        fin_msg = _(" + Finance expense recorded!") if summary.get("finance_transaction_id") else "."
        flash(
            _(
                "Checkout complete: %(stocked)d stocked item(s) received into Inventory, "
                "%(non_stocked)d non-stocked item(s) completed%(fin_msg)s",
                stocked=summary["stocked_to_inventory"],
                non_stocked=summary["completed_non_stocked"],
                fin_msg=fin_msg,
            ),
            "success",
        )
    except (ShoppingServiceError, ValueError) as exc:
        flash(_("Checkout failed: %(error)s", error=exc), "danger")

    return _redirect_back("shopping.lists_workspace", list_id=list_id)

@shopping_bp.route("/lists/quick-add", methods=["POST"])
@require_permission("shopping", "WRITE")
def quick_add_shopping_item():
    """Quickly add an item by name or item_id to the user's default shopping list."""
    from decimal import Decimal
    from flask_login import current_user

    try:
        list_id = request.form.get("list_id", type=int) or getattr(current_user, "default_shopping_list_id", None)
        if not list_id:
            raise ShoppingServiceError("No default shopping list configured.")

        item_id = request.form.get("item_id", type=int)
        item_name = request.form.get("item_name", "").strip()
        quantity = Decimal(str(request.form.get("quantity") or "1"))

        if not item_id and item_name:
            item_obj = db.session.scalar(
                db.select(InventoryItem).filter(
                    db.func.lower(InventoryItem.name) == item_name.lower()
                )
            )
            if not item_obj:
                default_unit = db.session.scalar(
                    db.select(InventoryUnit).filter_by(code="pcs")
                ) or db.session.scalar(db.select(InventoryUnit))
                if not default_unit:
                    default_unit = InventoryUnit(
                        code="pcs", name="Pieces", allow_decimals=False
                    )
                    db.session.add(default_unit)
                    db.session.flush()
                item_obj = InventoryItem(
                    name=item_name[:120],
                    unit_id=default_unit.id,
                    is_stocked=False,
                    min_quantity=Decimal("0"),
                )
                db.session.add(item_obj)
                db.session.flush()
            item_id = item_obj.id

        if not item_id:
            raise ShoppingServiceError("Item is required.")

        add_item_to_shopping_list(list_id=list_id, item_id=item_id, planned_quantity=quantity)
        flash(_("Item added to shopping list."), "success")
    except Exception as exc:
        flash(_("Could not add shopping item: %(error)s", error=exc), "danger")

    next_url = request.form.get("next") or url_for("shopping.lists_workspace", list_id=list_id)
    return redirect(next_url)

# =====================================================================
# v10.4.0 — ONLINE ORDERS TRACKING WORKSPACE
# =====================================================================


def _parse_opt_date(val: str | None) -> date | None:
    raw = (val or "").strip()
    if not raw:
        return None
    return date.fromisoformat(raw)


@shopping_bp.route("/orders", methods=["GET"])
@require_permission("shopping", "READ")
def online_orders():
    """Render Online Orders tracking dashboard with KPI summary, filters, and putaway/finance modals."""
    status_filter = request.args.get("status", "active").strip().lower()
    vendor_payee_id = request.args.get("vendor_payee_id", type=int)
    carrier_payee_id = request.args.get("carrier_payee_id", type=int)
    delivery_type = request.args.get("delivery_type", "").strip().upper()
    q = request.args.get("q", "").strip()

    stmt = db.select(OnlineOrder).order_by(
        OnlineOrder.pickup_deadline.asc().nullslast(),
        OnlineOrder.expected_delivery_date.asc().nullslast(),
        OnlineOrder.order_date.desc(),
        OnlineOrder.id.desc(),
    )

    if status_filter == "active":
        stmt = stmt.filter(OnlineOrder.status.notin_(("DELIVERED", "CANCELLED")))
    elif status_filter.upper() in ONLINE_ORDER_STATUSES:
        stmt = stmt.filter(OnlineOrder.status == status_filter.upper())

    if vendor_payee_id:
        stmt = stmt.filter(OnlineOrder.vendor_payee_id == vendor_payee_id)
    if carrier_payee_id:
        stmt = stmt.filter(OnlineOrder.carrier_payee_id == carrier_payee_id)
    if delivery_type in DELIVERY_TYPES:
        stmt = stmt.filter(OnlineOrder.delivery_type == delivery_type)
    if q:
        like_q = f"%{q}%"
        stmt = stmt.filter(
            db.or_(
                OnlineOrder.order_number.ilike(like_q),
                OnlineOrder.tracking_number.ilike(like_q),
                OnlineOrder.pickup_code.ilike(like_q),
                OnlineOrder.note.ilike(like_q),
            )
        )

    orders = db.session.scalars(stmt).all()

    all_orders = db.session.scalars(db.select(OnlineOrder)).all()
    kpi = {
        "ordered": sum(1 for o in all_orders if o.status in ("ORDERED", "PACKED")),
        "shipped": sum(1 for o in all_orders if o.status == "SHIPPED"),
        "ready": sum(1 for o in all_orders if o.status == "READY_FOR_PICKUP"),
        "delivered": sum(1 for o in all_orders if o.status == "DELIVERED"),
    }

    payees = db.session.scalars(
        db.select(Payee).filter_by(is_active=True).order_by(Payee.name.asc())
    ).all()
    carrier_payees = [p for p in payees if p.category_type == "CARRIER"] + [
        p for p in payees if p.category_type != "CARRIER"
    ]
    currencies = db.session.scalars(
        db.select(Currency).filter_by(is_active=True).order_by(Currency.code.asc())
    ).all()
    wallets = db.session.scalars(
        db.select(Wallet).filter_by(is_active=True).order_by(Wallet.name.asc())
    ).all()
    bins = db.session.scalars(
        db.select(InventoryBin).filter_by(is_active=True).order_by(InventoryBin.location_id.asc(), InventoryBin.name.asc())
    ).all()
    fin_categories = db.session.scalars(
        db.select(FinanceCategory).filter_by(is_active=True, type="EXPENSE").order_by(FinanceCategory.name.asc())
    ).all()
    open_list_items = db.session.scalars(
        db.select(ShoppingListItem)
        .filter(ShoppingListItem.status.in_(("NEEDED", "IN_CART")))
        .order_by(ShoppingListItem.list_id.asc(), ShoppingListItem.id.desc())
    ).all()

    return render_template(
        "shopping/orders.html",
        orders=orders,
        kpi=kpi,
        payees=payees,
        carrier_payees=carrier_payees,
        currencies=currencies,
        wallets=wallets,
        bins=bins,
        fin_categories=fin_categories,
        open_list_items=open_list_items,
        order_statuses=ONLINE_ORDER_STATUSES,
        delivery_types=DELIVERY_TYPES,
        payment_statuses=PAYMENT_STATUSES,
        status_filter=status_filter,
        today=date.today(),
    )


@shopping_bp.route("/orders/create", methods=["POST"])
@require_permission("shopping", "WRITE")
def create_online_order_route():
    """Create a new online order, optionally attaching selected shopping list items."""
    try:
        vendor_payee_id = request.form.get("vendor_payee_id", type=int)
        if not vendor_payee_id:
            raise ShoppingServiceError("Vendor payee is required.")

        raw_item_ids = request.form.getlist("list_item_ids")
        list_item_ids = [int(x) for x in raw_item_ids if str(x).strip().isdigit()]

        order = create_online_order(
            vendor_payee_id=vendor_payee_id,
            list_item_ids=list_item_ids,
            carrier_payee_id=request.form.get("carrier_payee_id", type=int) or None,
            order_number=request.form.get("order_number"),
            status=request.form.get("status", "ORDERED"),
            delivery_type=request.form.get("delivery_type", "COURIER"),
            tracking_number=request.form.get("tracking_number"),
            tracking_url=request.form.get("tracking_url"),
            pickup_code=request.form.get("pickup_code"),
            order_date=_parse_opt_date(request.form.get("order_date")),
            expected_delivery_date=_parse_opt_date(request.form.get("expected_delivery_date")),
            pickup_deadline=_parse_opt_date(request.form.get("pickup_deadline")),
            shipping_cost=request.form.get("shipping_cost", "0") or "0",
            currency_code=request.form.get("currency_code") or getattr(current_user, "default_currency_code", "HUF") or "HUF",
            payment_status=request.form.get("payment_status", "PREPAID"),
            note=request.form.get("note"),
        )
        flash(
            _("Online order created for '%(vendor)s' (%(count)d item(s)).", vendor=order.vendor_payee.name, count=len(order.items)),
            "success",
        )
    except (ShoppingServiceError, ValueError) as exc:
        flash(_("Could not create online order: %(error)s", error=exc), "danger")

    return _redirect_back("shopping.online_orders")


@shopping_bp.route("/orders/<int:order_id>/edit", methods=["POST"])
@require_permission("shopping", "WRITE")
def edit_online_order_route(order_id: int):
    """Update an existing online order's vendor, carrier, tracking info, dates, costs, and status."""
    if db.session.get(OnlineOrder, order_id) is None:
        abort(404)

    try:
        carrier_id = request.form.get("carrier_payee_id", type=int)
        update_online_order(
            order_id=order_id,
            vendor_payee_id=request.form.get("vendor_payee_id", type=int),
            carrier_payee_id=carrier_id,
            clear_carrier=(carrier_id is None),
            order_number=request.form.get("order_number", ""),
            status=request.form.get("status"),
            delivery_type=request.form.get("delivery_type"),
            tracking_number=request.form.get("tracking_number", ""),
            tracking_url=request.form.get("tracking_url", ""),
            pickup_code=request.form.get("pickup_code", ""),
            order_date=_parse_opt_date(request.form.get("order_date")),
            expected_delivery_date=_parse_opt_date(request.form.get("expected_delivery_date")),
            pickup_deadline=_parse_opt_date(request.form.get("pickup_deadline")),
            shipping_cost=request.form.get("shipping_cost", "0") or "0",
            currency_code=request.form.get("currency_code"),
            payment_status=request.form.get("payment_status"),
            note=request.form.get("note", ""),
        )
        flash(_("Online order #%(id)s updated.", id=order_id), "success")
    except (ShoppingServiceError, ValueError) as exc:
        flash(_("Could not update online order: %(error)s", error=exc), "danger")

    return _redirect_back("shopping.online_orders")


@shopping_bp.route("/orders/<int:order_id>/status", methods=["POST"])
@require_permission("shopping", "WRITE")
def quick_status_online_order_route(order_id: int):
    """Quickly advance or change an online order's status."""
    try:
        new_status = request.form.get("status", "").strip().upper()
        order = set_online_order_status(order_id, new_status)
        flash(_("Order #%(id)s status changed to %(status)s.", id=order.id, status=_(order.status)), "success")
    except ShoppingServiceError as exc:
        flash(str(exc), "danger")
    return _redirect_back("shopping.online_orders")


@shopping_bp.route("/orders/<int:order_id>/attach", methods=["POST"])
@require_permission("shopping", "WRITE")
def attach_order_items_route(order_id: int):
    """Attach additional open shopping list items to an online order."""
    try:
        item_ids = [int(x) for x in request.form.getlist("list_item_ids") if str(x).strip().isdigit()]
        count = attach_items_to_online_order(order_id, item_ids)
        flash(_("Attached %(count)d item(s) to order #%(id)s.", count=count, id=order_id), "success")
    except ShoppingServiceError as exc:
        flash(str(exc), "danger")
    return _redirect_back("shopping.online_orders")


@shopping_bp.route("/orders/items/<int:list_item_id>/detach", methods=["POST"])
@require_permission("shopping", "WRITE")
def detach_order_item_route(list_item_id: int):
    """Detach an item from its online order and return it to NEEDED on its shopping list."""
    try:
        line = detach_item_from_online_order(list_item_id)
        flash(_("Returned '%(name)s' to shopping list.", name=line.item.name), "info")
    except ShoppingServiceError as exc:
        flash(str(exc), "danger")
    return _redirect_back("shopping.online_orders")


@shopping_bp.route("/orders/<int:order_id>/receive", methods=["POST"])
@require_permission("shopping", "WRITE")
def receive_online_order_route(order_id: int):
    """Mark order delivered, receive stocked items into Inventory, and optionally log Finance expense."""
    try:
        fallback_bin_id = request.form.get("fallback_bin_id", type=int) or None
        wallet_id = request.form.get("wallet_id", type=int) or None
        paid_amount = request.form.get("paid_amount", "").strip() or None
        wallet_amount = request.form.get("wallet_amount", "").strip() or None
        shipping_category_id = request.form.get("shipping_category_id", type=int) or None

        summary = receive_online_order_to_inventory(order_id=order_id, fallback_bin_id=fallback_bin_id)
        fin_msg = ""
        if wallet_id:
            order = db.session.get(OnlineOrder, order_id)
            if order and not order.linked_transaction_id:
                record_online_order_finance(
                    order_id=order_id,
                    wallet_id=wallet_id,
                    paid_amount=paid_amount,
                    wallet_amount=wallet_amount,
                    shipping_category_id=shipping_category_id,
                )
                fin_msg = str(_(" + Finance expense recorded!"))

        flash(
            _(
                "Order delivered: %(stocked)d stocked item(s) received into Inventory, %(non_stocked)d non-stocked completed%(fin_msg)s",
                stocked=summary["stocked_to_inventory"],
                non_stocked=summary["completed_non_stocked"],
                fin_msg=fin_msg,
            ),
            "success",
        )
    except (ShoppingServiceError, ValueError) as exc:
        flash(_("Could not receive online order: %(error)s", error=exc), "danger")

    return _redirect_back("shopping.online_orders")


@shopping_bp.route("/orders/<int:order_id>/finance", methods=["POST"])
@require_permission("shopping", "WRITE")
def record_online_order_finance_route(order_id: int):
    """Record a Finance expense (with category splits + shipping split) for an online order."""
    try:
        wallet_id = request.form.get("wallet_id", type=int)
        if not wallet_id:
            raise ShoppingServiceError("Please select a payment wallet.")
        record_online_order_finance(
            order_id=order_id,
            wallet_id=wallet_id,
            paid_amount=request.form.get("paid_amount", "").strip() or None,
            wallet_amount=request.form.get("wallet_amount", "").strip() or None,
            shipping_category_id=request.form.get("shipping_category_id", type=int) or None,
        )
        flash(_("Finance expense recorded for online order #%(id)s.", id=order_id), "success")
    except (ShoppingServiceError, ValueError) as exc:
        flash(_("Could not record finance expense: %(error)s", error=exc), "danger")

    return _redirect_back("shopping.online_orders")


@shopping_bp.route("/orders/<int:order_id>/delete", methods=["POST"])
@require_permission("shopping", "WRITE")
def delete_online_order_route(order_id: int):
    """Delete an online order and release any non-purchased items back to NEEDED."""
    try:
        delete_online_order(order_id)
        flash(_("Online order deleted."), "info")
    except ShoppingServiceError as exc:
        flash(str(exc), "danger")
    return _redirect_back("shopping.online_orders")
