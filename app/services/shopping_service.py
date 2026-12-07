"""Business logic and service layer for Stores, Aisle Routing, and Shopping Lists (v3.2.0)."""
from datetime import date, datetime, timezone
from decimal import Decimal
from flask_login import current_user
from sqlalchemy import func
from app.extensions import db
from app.models.inventory import InventoryCategory, InventoryItem, InventoryUnit
from app.models.shopping import (
    Country,
    Currency,
    ShoppingList,
    ShoppingListItem,
    OnlineOrder,
    Store,
    StoreCategory,
)
from app.models.tag import GlobalTag
from app.services.inventory_service import (
    InventoryServiceError,
    get_low_stock_alerts,
    receive_stock,
)
from app.services.task_service import resolve_tags

VALID_LIST_STATUSES = {"ACTIVE", "ARCHIVED"}
VALID_ITEM_STATUSES = {"NEEDED", "IN_CART", "ORDERED", "PURCHASED"}
ONLINE_ORDER_STATUSES = (
    "ORDERED",
    "PACKED",
    "SHIPPED",
    "READY_FOR_PICKUP",
    "DELIVERED",
    "CANCELLED",
)
DELIVERY_TYPES = (
    "COURIER",
    "PARCEL_LOCKER",
    "PICKUP_POINT",
    "STORE_PICKUP",
    "POST",
)
PAYMENT_STATUSES = ("PREPAID", "COD")


class ShoppingServiceError(Exception):
    """Custom exception raised for invalid store or shopping list operations."""


def _get_current_user_id() -> int | None:
    """Safely return current authenticated user ID or None."""
    if current_user and current_user.is_authenticated:
        return current_user.id
    return None


def create_store(
    code: str,
    name: str,
    country_code: str,
    currency_code: str | None = None,
    city_or_address: str | None = None,
    color_code: str = "#0d6efd",
    icon_class: str = "bi-shop",
    tag_ids: list[int] | None = None,
    inline_tag_names: str | list[str] | None = None,
) -> Store:
    """Create a new store linked to a country and currency (defaults to country's currency if omitted)."""
    clean_code = code.strip().upper()
    clean_name = name.strip()
    clean_country = country_code.strip().upper()

    if not clean_code or not clean_name or not clean_country:
        raise ShoppingServiceError("Store code, name, and country code are required.")

    country = db.session.get(Country, clean_country)
    if not country:
        raise ShoppingServiceError(f"Country '{clean_country}' not found.")

    eff_currency_code = (
        currency_code.strip().upper()
        if currency_code and currency_code.strip()
        else country.default_currency_code
    )
    if not eff_currency_code or not db.session.get(Currency, eff_currency_code):
        raise ShoppingServiceError(f"Valid currency is required (got '{eff_currency_code}').")

    existing = db.session.scalar(
        db.select(Store).filter(func.upper(Store.code) == clean_code)
    )
    if existing:
        raise ShoppingServiceError(f"Store with code '{clean_code}' already exists.")

    store = Store(
        code=clean_code[:32],
        name=clean_name[:120],
        country_code=clean_country,
        currency_code=eff_currency_code,
        city_or_address=city_or_address.strip()[:255] if city_or_address else None,
        color_code=(color_code or "#0d6efd").strip()[:32],
        icon_class=(icon_class or "bi-shop").strip()[:64],
        is_active=True,
    )
    store.tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tag_names)
    db.session.add(store)
    db.session.commit()
    return store


def set_store_category_order(
    store_id: int,
    category_id: int,
    aisle_order: int = 100,
    aisle_label: str | None = None,
) -> StoreCategory:
    """Assign or update an InventoryCategory's walk-through aisle_order for a Store."""
    store = db.session.get(Store, store_id)
    if not store:
        raise ShoppingServiceError("Store not found.")

    category = db.session.get(InventoryCategory, category_id)
    if not category:
        raise ShoppingServiceError("Product category not found.")

    mapping = db.session.scalar(
        db.select(StoreCategory).filter_by(store_id=store_id, category_id=category_id)
    )
    if mapping:
        mapping.aisle_order = int(aisle_order)
        mapping.aisle_label = aisle_label.strip()[:64] if aisle_label else None
    else:
        mapping = StoreCategory(
            store_id=store_id,
            category_id=category_id,
            aisle_order=int(aisle_order),
            aisle_label=aisle_label.strip()[:64] if aisle_label else None,
        )
        db.session.add(mapping)

    db.session.commit()
    return mapping


def remove_store_category(store_id: int, category_id: int) -> None:
    """Remove a category mapping from a store."""
    mapping = db.session.scalar(
        db.select(StoreCategory).filter_by(store_id=store_id, category_id=category_id)
    )
    if mapping:
        db.session.delete(mapping)
        db.session.commit()

def replace_store_aisles(
    store_id: int,
    ordered_category_ids: list[int],
) -> list[StoreCategory]:
    """Replace a store's entire category walk-through sequence with the ordered list (1, 2, 3...)."""
    store = db.session.get(Store, store_id)
    if not store:
        raise ShoppingServiceError("Store not found.")

    # Preserve any existing aisle_label for categories that remain selected
    existing_labels = {
        sc.category_id: sc.aisle_label
        for sc in db.session.scalars(
            db.select(StoreCategory).filter_by(store_id=store_id)
        ).all()
    }

    db.session.execute(
        db.delete(StoreCategory).where(StoreCategory.store_id == store_id)
    )
    db.session.flush()

    seen: set[int] = set()
    created: list[StoreCategory] = []
    seq = 1
    for cid in ordered_category_ids:
        if not cid or cid in seen:
            continue
        cat = db.session.get(InventoryCategory, int(cid))
        if not cat:
            continue
        seen.add(int(cid))
        sc = StoreCategory(
            store_id=store_id,
            category_id=int(cid),
            aisle_order=seq,
            aisle_label=existing_labels.get(int(cid)),
        )
        db.session.add(sc)
        created.append(sc)
        seq += 1

    db.session.commit()
    return created


def create_catalog_item(
    name: str,
    unit_id: int,
    category_id: int | None = None,
    is_stocked: bool = True,
    sku: str | None = None,
    default_bin_id: int | None = None,
    min_quantity: Decimal | float | str = 0,
    notes: str | None = None,
    track_expiration: bool = False,
) -> InventoryItem:
    """Create a unified Master Catalog item (either stocked for Inventory+Shopping or non-stocked for Shopping only)."""
    clean_name = name.strip()
    if not clean_name:
        raise ShoppingServiceError("Item name is required.")

    unit = db.session.get(InventoryUnit, unit_id)
    if not unit:
        raise ShoppingServiceError("Unit of measure not found.")

    clean_sku = sku.strip()[:64] if sku and sku.strip() else None
    if clean_sku:
        existing_sku = db.session.scalar(db.select(InventoryItem).filter_by(sku=clean_sku))
        if existing_sku:
            raise ShoppingServiceError(f"An item with SKU '{clean_sku}' already exists.")

    eff_min_qty = Decimal(str(min_quantity or 0)) if is_stocked else Decimal("0.000")
    eff_bin_id = default_bin_id if is_stocked else None

    item = InventoryItem(
        name=clean_name[:150],
        sku=clean_sku,
        category_id=category_id,
        unit_id=unit.id,
        default_bin_id=eff_bin_id,
        min_quantity=eff_min_qty,
        notes=notes.strip()[:500] if notes else None,
        is_stocked=bool(is_stocked),
        track_expiration=bool(track_expiration) and bool(is_stocked),
        is_active=True,
    )
    db.session.add(item)
    db.session.commit()
    return item


def create_shopping_list(
    name: str,
    default_store_id: int | None = None,
    tag_ids: list[int] | None = None,
    inline_tag_names: str | list[str] | None = None,
) -> ShoppingList:
    """Create a new shopping list."""
    clean_name = name.strip()
    if not clean_name:
        raise ShoppingServiceError("Shopping list name is required.")

    slist = ShoppingList(
        name=clean_name[:120],
        default_store_id=default_store_id,
        status="ACTIVE",
        created_by_id=_get_current_user_id(),
    )
    slist.tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tag_names)
    db.session.add(slist)
    db.session.commit()
    return slist


def add_item_to_shopping_list(
    list_id: int,
    item_id: int,
    planned_quantity: Decimal | float | str = 1,
    preferred_store_id: int | None = None,
    unit_price: Decimal | float | str | None = None,
    note: str | None = None,
    tag_ids: list[int] | None = None,
    inline_tag_names: str | list[str] | None = None,
    merge_if_needed: bool = True,
) -> ShoppingListItem:
    """Add an item from the master catalog to a shopping list (merges quantity if already NEEDED on list)."""
    slist = db.session.get(ShoppingList, list_id)
    if not slist:
        raise ShoppingServiceError("Shopping list not found.")

    item = db.session.get(InventoryItem, item_id)
    if not item or not item.is_active:
        raise ShoppingServiceError("Catalog item not found or inactive.")

    qty = Decimal(str(planned_quantity))
    if qty <= 0:
        raise ShoppingServiceError("Planned quantity must be greater than zero.")

    if not item.unit.allow_decimals and qty % 1 != 0:
        raise ShoppingServiceError(f"Unit '{item.unit.code}' does not allow decimal quantities.")

    resolved_item_tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tag_names)

    if merge_if_needed:
        existing_line = db.session.scalar(
            db.select(ShoppingListItem).filter_by(
                list_id=list_id,
                item_id=item_id,
                status="NEEDED",
            )
        )
        if existing_line:
            existing_line.planned_quantity += qty
            if preferred_store_id is not None:
                existing_line.preferred_store_id = preferred_store_id
            if unit_price is not None and str(unit_price).strip() != "":
                existing_line.unit_price = Decimal(str(unit_price))
            if note:
                existing_line.note = note.strip()[:255]
            if resolved_item_tags:
                merged_tags = {t.id: t for t in existing_line.tags}
                for t in resolved_item_tags:
                    merged_tags[t.id] = t
                existing_line.tags = list(merged_tags.values())
            db.session.commit()
            return existing_line

    line = ShoppingListItem(
        list_id=list_id,
        item_id=item_id,
        planned_quantity=qty,
        preferred_store_id=preferred_store_id,
        unit_price=Decimal(str(unit_price)) if unit_price is not None and str(unit_price).strip() != "" else None,
        status="NEEDED",
        note=note.strip()[:255] if note else None,
        added_by_id=_get_current_user_id(),
    )
    line.tags = resolved_item_tags
    db.session.add(line)
    db.session.commit()
    return line


def query_shopping_list_items(
    list_id: int,
    store_id: int | None = None,
    include_uncategorized: bool = True,
    category_id: int | None = None,
    tag_id: int | None = None,
    include_purchased: bool = False,
) -> list[dict]:
    """
    Filter and sort shopping list items for In-Store navigation.
    - When `store_id` is set:
      * Filters to items whose category is mapped in `StoreCategory` for `store_id`
        (or where `preferred_store_id == store_id`).
      * If `include_uncategorized` is True, also includes items with `category_id == None`.
      * Sorts by `(store_category.aisle_order ASC, category.name ASC, item.name ASC)`.
    - Returns list of dicts: `{"line": ShoppingListItem, "aisle_order": int | None, "aisle_label": str | None}`.
    """
    stmt = db.select(ShoppingListItem).filter_by(list_id=list_id)
    if not include_purchased:
        stmt = stmt.filter(ShoppingListItem.status.in_(["NEEDED", "IN_CART"]))

    if tag_id:
        stmt = stmt.filter(ShoppingListItem.tags.any(GlobalTag.id == tag_id))

    lines = list(db.session.scalars(stmt).all())

    if category_id is not None:
        if category_id == 0:
            lines = [ln for ln in lines if ln.item.category_id is None]
        else:
            lines = [ln for ln in lines if ln.item.category_id == category_id]

    store_cat_map: dict[int, StoreCategory] = {}
    if store_id is not None:
        mappings = db.session.scalars(
            db.select(StoreCategory).filter_by(store_id=store_id)
        ).all()
        store_cat_map = {m.category_id: m for m in mappings}

        filtered_lines: list[ShoppingListItem] = []
        for ln in lines:
            # If line is explicitly pinned to a DIFFERENT preferred store, hide it in current store
            if ln.preferred_store_id is not None and ln.preferred_store_id != store_id:
                continue

            cat_id = ln.item.category_id
            if cat_id is None:
                if include_uncategorized or ln.preferred_store_id == store_id:
                    filtered_lines.append(ln)
            elif cat_id in store_cat_map or ln.preferred_store_id == store_id:
                filtered_lines.append(ln)

        lines = filtered_lines

    decorated: list[dict] = []
    for ln in lines:
        cat_id = ln.item.category_id
        sc = store_cat_map.get(cat_id) if (store_id and cat_id) else None
        aisle_order = sc.aisle_order if sc is not None else 999999
        cat_name = ln.item.category.name if ln.item.category else "ZZZ_Uncategorized"
        decorated.append(
            {
                "line": ln,
                "aisle_order": sc.aisle_order if sc is not None else None,
                "aisle_label": sc.aisle_label if sc is not None else None,
                "_sort_key": (
                    0 if ln.status == "NEEDED" else (1 if ln.status == "IN_CART" else 2),
                    aisle_order,
                    cat_name.lower(),
                    ln.item.name.lower(),
                ),
            }
        )

    decorated.sort(key=lambda d: d["_sort_key"])
    for d in decorated:
        d.pop("_sort_key", None)
    return decorated


def toggle_cart_item(
    list_item_id: int,
    purchased_quantity: Decimal | float | str | None = None,
    unit_price: Decimal | float | str | None = None,
) -> ShoppingListItem:
    """Toggle a shopping list item between NEEDED and IN_CART."""
    line = db.session.get(ShoppingListItem, list_item_id)
    if not line:
        raise ShoppingServiceError("Shopping list item not found.")

    if line.status == "NEEDED":
        line.status = "IN_CART"
        line.purchased_quantity = (
            Decimal(str(purchased_quantity))
            if purchased_quantity is not None and str(purchased_quantity).strip() != ""
            else line.planned_quantity
        )
        if unit_price is not None and str(unit_price).strip() != "":
            line.unit_price = Decimal(str(unit_price))
        line.checked_at = datetime.now(timezone.utc)
    else:
        line.status = "NEEDED"
        line.checked_at = None

    db.session.commit()
    return line


def import_low_stock_to_list(list_id: int) -> list[ShoppingListItem]:
    """Import all low-stock inventory items onto the target shopping list based on shortage quantity."""
    slist = db.session.get(ShoppingList, list_id)
    if not slist:
        raise ShoppingServiceError("Shopping list not found.")

    alerts = get_low_stock_alerts()
    imported_lines: list[ShoppingListItem] = []

    for alert in alerts:
        item = alert["item"]
        shortage = Decimal(str(alert["shortage"]))
        if shortage <= 0:
            shortage = Decimal("1") if not item.unit.allow_decimals else Decimal("1.000")
        elif not item.unit.allow_decimals and shortage % 1 != 0:
            shortage = Decimal(str(int(shortage) + 1))

        existing = db.session.scalar(
            db.select(ShoppingListItem).filter_by(
                list_id=list_id,
                item_id=item.id,
                status="NEEDED",
            )
        )
        if existing:
            if existing.planned_quantity < shortage:
                existing.planned_quantity = shortage
            imported_lines.append(existing)
        else:
            new_line = ShoppingListItem(
                list_id=list_id,
                item_id=item.id,
                planned_quantity=shortage,
                status="NEEDED",
                note="Auto-imported from Low-Stock Alert",
                added_by_id=_get_current_user_id(),
            )
            db.session.add(new_line)
            imported_lines.append(new_line)

    db.session.commit()
    return imported_lines


def checkout_cart_items(
    list_id: int,
    fallback_bin_id: int | None = None,
    wallet_id: int | None = None,
    store_id: int | None = None,
    paid_amount: Decimal | float | str | None = None,
    wallet_amount: Decimal | float | str | None = None,
) -> dict:
    """Process all IN_CART items: put away stocked items into Inventory and optionally record a category-grouped Finance expense."""
    slist = db.session.get(ShoppingList, list_id)
    if not slist:
        raise ShoppingServiceError("Shopping list not found.")

    in_cart_lines = db.session.scalars(
        db.select(ShoppingListItem).filter_by(list_id=list_id, status="IN_CART")
    ).all()

    if not in_cart_lines:
        raise ShoppingServiceError("No items in cart to checkout.")

    stocked_count = 0
    non_stocked_count = 0
    calculated_total = Decimal("0.00")
    all_lines_priced = True

    for line in in_cart_lines:
        qty = (
            Decimal(str(line.purchased_quantity))
            if line.purchased_quantity is not None and line.purchased_quantity > 0
            else Decimal(str(line.planned_quantity))
        )
        line.purchased_quantity = qty

        if line.unit_price is not None and Decimal(str(line.unit_price)) > 0:
            line_cost = (qty * Decimal(str(line.unit_price))).quantize(Decimal("0.01"))
            calculated_total += line_cost
        else:
            all_lines_priced = False

        item = line.item
        if item.is_stocked:
            target_bin_id = item.default_bin_id or fallback_bin_id
            if not target_bin_id:
                raise ShoppingServiceError(
                    f"Stocked item '{item.name}' has no default storage bin and no fallback bin was selected."
                )

            receive_stock(
                item_id=item.id,
                bin_id=target_bin_id,
                quantity=qty,
                unit_cost=line.unit_price,
                note=f"Shopping list checkout: {slist.name}",
            )
            stocked_count += 1
        else:
            non_stocked_count += 1

        line.status = "PURCHASED"
        line.checked_at = datetime.now(timezone.utc)

    # Optional Finance Transaction Recording (Grouped by Category)
    created_txn_id = None
    if wallet_id:
        from app.models.finance import FinanceCategory, Payee, Wallet
        from app.services.finance_service import (
            create_transaction,
            sync_inventory_categories_to_finance,
        )

        wallet = db.session.get(Wallet, wallet_id)
        if not wallet:
            raise ShoppingServiceError("Selected payment wallet not found.")

        final_total = (
            Decimal(str(paid_amount)).quantize(Decimal("0.01"))
            if paid_amount is not None and str(paid_amount).strip() != "" and Decimal(str(paid_amount)) > 0
            else calculated_total
        )

        # Resolve store & payee
        eff_store_id = store_id or slist.default_store_id
        store = db.session.get(Store, eff_store_id) if eff_store_id else None
        txn_currency = store.currency_code if store else wallet.currency_code

        payee_id = None
        if store:
            payee = db.session.scalar(db.select(Payee).filter_by(store_id=store.id))
            if not payee:
                payee = db.session.scalar(db.select(Payee).filter_by(name=store.name))
            if not payee:
                payee = Payee(
                    name=store.name,
                    category_type="MERCHANT",
                    store_id=store.id,
                )
                db.session.add(payee)
                db.session.flush()
            payee_id = payee.id

        # Ensure all inventory categories have a FinanceCategory pair
        sync_inventory_categories_to_finance()

        # Fallback category if an item on the shopping list had no inventory category
        fallback_fin_cat = db.session.scalar(
            db.select(FinanceCategory).filter_by(type="EXPENSE").order_by(FinanceCategory.id.asc())
        )
        if not fallback_fin_cat:
            fallback_fin_cat = FinanceCategory(name="General Shopping", type="EXPENSE", color_code="#0d6efd")
            db.session.add(fallback_fin_cat)
            db.session.flush()

        # Group cart items by FinanceCategory: {fin_cat_id: {"amount": Decimal, "items": list[str]}}
        grouped_splits: dict[int, dict] = {}
        for line in in_cart_lines:
            fin_cat = None
            if line.item.category_id:
                fin_cat = db.session.scalar(
                    db.select(FinanceCategory).filter_by(inv_category_id=line.item.category_id)
                )
            fin_cat = fin_cat or fallback_fin_cat

            qty = line.purchased_quantity or line.planned_quantity
            line_amt = (
                (Decimal(str(qty)) * Decimal(str(line.unit_price))).quantize(Decimal("0.01"))
                if line.unit_price is not None and Decimal(str(line.unit_price)) > 0
                else Decimal("0.00")
            )
            q_clean = int(qty) if qty % 1 == 0 else qty
            item_label = f"{line.item.name} ({q_clean} {line.item.unit.code})"


            if fin_cat.id not in grouped_splits:
                grouped_splits[fin_cat.id] = {
                    "category_id": fin_cat.id,
                    "amount": Decimal("0.00"),
                    "items": [],
                }
            grouped_splits[fin_cat.id]["amount"] += line_amt
            grouped_splits[fin_cat.id]["items"].append(item_label)

        splits_payload = []
        for g in grouped_splits.values():
            splits_payload.append({
                "category_id": g["category_id"],
                "amount": g["amount"],
                "description": ", ".join(g["items"])[:255],
            })

        # Transaction is finalized only if all categories have a positive amount and sum matches final_total
        splits_sum = sum(s["amount"] for s in splits_payload)
        any_zero_cat = any(s["amount"] <= 0 for s in splits_payload)
        is_pending = (
            not all_lines_priced
            or any_zero_cat
            or final_total <= 0
            or abs(splits_sum - final_total) > Decimal("0.01")
        )

        txn = create_transaction(
            transaction_type="EXPENSE",
            total_amount=final_total,
            currency_code=txn_currency,
            source_wallet_id=wallet.id,
            payee_id=payee_id,
            description=f"Shopping Checkout: {slist.name}",
            wallet_amount=wallet_amount,
            splits=splits_payload,
            is_pending_override=is_pending,
        )
        created_txn_id = txn.id

    db.session.commit()
    return {
        "total_checked_out": stocked_count + non_stocked_count,
        "stocked_to_inventory": stocked_count,
        "completed_non_stocked": non_stocked_count,
        "finance_transaction_id": created_txn_id,
    }

def update_store(
    store_id: int,
    name: str,
    country_code: str,
    currency_code: str | None = None,
    city_or_address: str | None = None,
    color_code: str = "#0d6efd",
    icon_class: str = "bi-shop",
    is_active: bool = True,
    tag_ids: list[int] | None = None,
    inline_tag_names: str | list[str] | None = None,
) -> Store:
    """Update an existing store's metadata, country, currency, active flag, and global tags."""
    store = db.session.get(Store, store_id)
    if not store:
        raise ShoppingServiceError("Store not found.")

    clean_name = name.strip()
    clean_country = country_code.strip().upper()
    if not clean_name or not clean_country:
        raise ShoppingServiceError("Store name and country code are required.")

    country = db.session.get(Country, clean_country)
    if not country:
        raise ShoppingServiceError(f"Country '{clean_country}' not found.")

    eff_currency_code = (
        currency_code.strip().upper()
        if currency_code and currency_code.strip()
        else country.default_currency_code
    )
    if not eff_currency_code or not db.session.get(Currency, eff_currency_code):
        raise ShoppingServiceError(f"Valid currency is required (got '{eff_currency_code}').")

    store.name = clean_name[:120]
    store.country_code = clean_country
    store.currency_code = eff_currency_code
    store.city_or_address = city_or_address.strip()[:255] if city_or_address else None
    store.color_code = (color_code or "#0d6efd").strip()[:32]
    store.icon_class = (icon_class or "bi-shop").strip()[:64]
    store.is_active = bool(is_active)
    if tag_ids is not None or inline_tag_names is not None:
        store.tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tag_names)

    db.session.commit()
    return store


def update_catalog_item(
    item_id: int,
    name: str,
    unit_id: int,
    category_id: int | None = None,
    is_stocked: bool = True,
    sku: str | None = None,
    default_bin_id: int | None = None,
    min_quantity: Decimal | float | str = 0,
    notes: str | None = None,
    track_expiration: bool = False,
) -> InventoryItem:
    """Update an existing unified Master Catalog item."""
    item = db.session.get(InventoryItem, item_id)
    if not item:
        raise ShoppingServiceError("Catalog item not found.")

    clean_name = name.strip()
    if not clean_name:
        raise ShoppingServiceError("Item name is required.")

    unit = db.session.get(InventoryUnit, unit_id)
    if not unit:
        raise ShoppingServiceError("Unit of measure not found.")

    clean_sku = sku.strip()[:64] if sku and sku.strip() else None
    if clean_sku and clean_sku != item.sku:
        existing_sku = db.session.scalar(db.select(InventoryItem).filter_by(sku=clean_sku))
        if existing_sku and existing_sku.id != item.id:
            raise ShoppingServiceError(f"An item with SKU '{clean_sku}' already exists.")

    item.name = clean_name[:150]
    item.sku = clean_sku
    item.category_id = category_id
    item.unit_id = unit.id
    item.is_stocked = bool(is_stocked)
    item.track_expiration = bool(track_expiration) and bool(is_stocked)
    item.default_bin_id = default_bin_id if is_stocked else None
    item.min_quantity = Decimal(str(min_quantity or 0)) if is_stocked else Decimal("0.000")
    item.notes = notes.strip()[:500] if notes else None

    db.session.commit()
    return item


def update_shopping_list(
    list_id: int,
    name: str,
    default_store_id: int | None = None,
    status: str = "ACTIVE",
    tag_ids: list[int] | None = None,
    inline_tag_names: str | list[str] | None = None,
) -> ShoppingList:
    """Update an existing shopping list's name, default store, status, and global tags."""
    slist = db.session.get(ShoppingList, list_id)
    if not slist:
        raise ShoppingServiceError("Shopping list not found.")

    clean_name = name.strip()
    if not clean_name:
        raise ShoppingServiceError("Shopping list name is required.")

    status_clean = (status or slist.status).strip().upper()
    if status_clean not in VALID_LIST_STATUSES:
        raise ShoppingServiceError(f"Invalid shopping list status '{status}'.")

    slist.name = clean_name[:120]
    slist.default_store_id = default_store_id
    slist.status = status_clean
    if tag_ids is not None or inline_tag_names is not None:
        slist.tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tag_names)

    db.session.commit()
    return slist


def update_shopping_list_item(
    list_item_id: int,
    planned_quantity: Decimal | float | str,
    preferred_store_id: int | None = None,
    unit_price: Decimal | float | str | None = None,
    note: str | None = None,
    tag_ids: list[int] | None = None,
    inline_tag_names: str | list[str] | None = None,
) -> ShoppingListItem:
    """Update a shopping list line item's quantity, price, preferred store, note, and global tags."""
    line = db.session.get(ShoppingListItem, list_item_id)
    if not line:
        raise ShoppingServiceError("Shopping list item not found.")

    qty = Decimal(str(planned_quantity))
    if qty <= 0:
        raise ShoppingServiceError("Planned quantity must be greater than zero.")

    if not line.item.unit.allow_decimals and qty % 1 != 0:
        raise ShoppingServiceError(f"Unit '{line.item.unit.code}' does not allow decimal quantities.")

    line.planned_quantity = qty
    line.preferred_store_id = preferred_store_id
    line.unit_price = (
        Decimal(str(unit_price))
        if unit_price is not None and str(unit_price).strip() != ""
        else None
    )
    line.note = note.strip()[:255] if note else None

    if tag_ids is not None or inline_tag_names is not None:
        line.tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tag_names)

    db.session.commit()
    return line

# =====================================================================
# v10.4.0 — ONLINE ORDERS TRACKING, PUTAWAY & FINANCE INTEGRATION
# =====================================================================


def _normalize_tracking_url(raw_url: str | None) -> str | None:
    clean = (raw_url or "").strip()
    if not clean:
        return None
    if not clean.startswith(("http://", "https://")):
        clean = f"https://{clean}"
    return clean[:512]


def create_online_order(
    *,
    vendor_payee_id: int,
    list_item_ids: list[int] | None = None,
    carrier_payee_id: int | None = None,
    order_number: str | None = None,
    status: str = "ORDERED",
    delivery_type: str = "COURIER",
    tracking_number: str | None = None,
    tracking_url: str | None = None,
    pickup_code: str | None = None,
    order_date: date | None = None,
    expected_delivery_date: date | None = None,
    pickup_deadline: date | None = None,
    shipping_cost: Decimal | float | str = 0,
    currency_code: str = "HUF",
    payment_status: str = "PREPAID",
    note: str | None = None,
) -> OnlineOrder:
    """Create a new online procurement order and optionally attach selected shopping list items."""
    from app.models.finance import Payee

    vendor = db.session.get(Payee, vendor_payee_id)
    if not vendor:
        raise ShoppingServiceError("Vendor payee is required.")

    carrier = db.session.get(Payee, carrier_payee_id) if carrier_payee_id else None
    clean_status = (status or "ORDERED").strip().upper()
    if clean_status not in ONLINE_ORDER_STATUSES:
        raise ShoppingServiceError(f"Invalid order status '{status}'.")

    clean_delivery = (delivery_type or "COURIER").strip().upper()
    if clean_delivery not in DELIVERY_TYPES:
        raise ShoppingServiceError(f"Invalid delivery type '{delivery_type}'.")

    clean_payment = (payment_status or "PREPAID").strip().upper()
    if clean_payment not in PAYMENT_STATUSES:
        raise ShoppingServiceError(f"Invalid payment status '{payment_status}'.")

    clean_curr = (currency_code or "HUF").strip().upper()
    if not db.session.get(Currency, clean_curr):
        raise ShoppingServiceError(f"Valid currency is required (got '{clean_curr}').")

    ship_dec = Decimal(str(shipping_cost or 0)).quantize(Decimal("0.01"))
    if ship_dec < 0:
        raise ShoppingServiceError("Shipping cost cannot be negative.")

    order = OnlineOrder(
        vendor_payee_id=vendor.id,
        carrier_payee_id=carrier.id if carrier else None,
        order_number=(order_number or "").strip()[:80] or None,
        status=clean_status,
        delivery_type=clean_delivery,
        tracking_number=(tracking_number or "").strip()[:120] or None,
        tracking_url=_normalize_tracking_url(tracking_url),
        pickup_code=(pickup_code or "").strip()[:64] or None,
        order_date=order_date or date.today(),
        expected_delivery_date=expected_delivery_date,
        pickup_deadline=pickup_deadline,
        delivered_at=datetime.now(timezone.utc) if clean_status == "DELIVERED" else None,
        shipping_cost=ship_dec,
        currency_code=clean_curr,
        payment_status=clean_payment,
        note=(note or "").strip()[:500] or None,
        created_by_id=_get_current_user_id(),
    )
    db.session.add(order)
    db.session.flush()

    if list_item_ids:
        for lid in list_item_ids:
            line = db.session.get(ShoppingListItem, int(lid))
            if line and line.status in ("NEEDED", "IN_CART"):
                line.online_order_id = order.id
                line.status = "ORDERED"

    db.session.commit()
    return order


def update_online_order(
    order_id: int,
    *,
    vendor_payee_id: int | None = None,
    carrier_payee_id: int | None = None,
    clear_carrier: bool = False,
    order_number: str | None = None,
    status: str | None = None,
    delivery_type: str | None = None,
    tracking_number: str | None = None,
    tracking_url: str | None = None,
    pickup_code: str | None = None,
    order_date: date | None = None,
    expected_delivery_date: date | None = None,
    pickup_deadline: date | None = None,
    shipping_cost: Decimal | float | str | None = None,
    currency_code: str | None = None,
    payment_status: str | None = None,
    note: str | None = None,
    release_items_on_cancel: bool = True,
) -> OnlineOrder:
    """Update metadata or status of an existing online order."""
    from app.models.finance import Payee

    order = db.session.get(OnlineOrder, order_id)
    if not order:
        raise ShoppingServiceError("Online order not found.")

    if vendor_payee_id is not None:
        vendor = db.session.get(Payee, vendor_payee_id)
        if not vendor:
            raise ShoppingServiceError("Vendor payee not found.")
        order.vendor_payee_id = vendor.id

    if clear_carrier:
        order.carrier_payee_id = None
    elif carrier_payee_id is not None:
        carrier = db.session.get(Payee, carrier_payee_id)
        if not carrier:
            raise ShoppingServiceError("Carrier payee not found.")
        order.carrier_payee_id = carrier.id

    if order_number is not None:
        order.order_number = order_number.strip()[:80] or None

    if status is not None:
        clean_status = status.strip().upper()
        if clean_status not in ONLINE_ORDER_STATUSES:
            raise ShoppingServiceError(f"Invalid order status '{status}'.")
        order.status = clean_status
        if clean_status == "DELIVERED" and not order.delivered_at:
            order.delivered_at = datetime.now(timezone.utc)
        elif clean_status == "CANCELLED" and release_items_on_cancel:
            for ln in list(order.items):
                if ln.status == "ORDERED":
                    ln.status = "NEEDED"
                    ln.online_order_id = None

    if delivery_type is not None:
        clean_deliv = delivery_type.strip().upper()
        if clean_deliv not in DELIVERY_TYPES:
            raise ShoppingServiceError(f"Invalid delivery type '{delivery_type}'.")
        order.delivery_type = clean_deliv

    if tracking_number is not None:
        order.tracking_number = tracking_number.strip()[:120] or None
    if tracking_url is not None:
        order.tracking_url = _normalize_tracking_url(tracking_url)
    if pickup_code is not None:
        order.pickup_code = pickup_code.strip()[:64] or None
    if order_date is not None:
        order.order_date = order_date
    if expected_delivery_date is not None or expected_delivery_date is None:
        # Caller passes explicit value (only override when caller provides field in routes)
        pass
    order.expected_delivery_date = expected_delivery_date
    order.pickup_deadline = pickup_deadline

    if shipping_cost is not None and str(shipping_cost).strip() != "":
        ship_dec = Decimal(str(shipping_cost)).quantize(Decimal("0.01"))
        if ship_dec < 0:
            raise ShoppingServiceError("Shipping cost cannot be negative.")
        order.shipping_cost = ship_dec

    if currency_code is not None and currency_code.strip():
        clean_curr = currency_code.strip().upper()
        if not db.session.get(Currency, clean_curr):
            raise ShoppingServiceError(f"Invalid currency '{clean_curr}'.")
        order.currency_code = clean_curr

    if payment_status is not None and payment_status.strip():
        clean_pay = payment_status.strip().upper()
        if clean_pay not in PAYMENT_STATUSES:
            raise ShoppingServiceError(f"Invalid payment status '{payment_status}'.")
        order.payment_status = clean_pay

    if note is not None:
        order.note = note.strip()[:500] or None

    db.session.commit()
    return order


def set_online_order_status(order_id: int, new_status: str) -> OnlineOrder:
    """Quickly transition an online order's status without modifying other fields."""
    order = db.session.get(OnlineOrder, order_id)
    if not order:
        raise ShoppingServiceError("Online order not found.")
    clean_status = (new_status or "").strip().upper()
    if clean_status not in ONLINE_ORDER_STATUSES:
        raise ShoppingServiceError(f"Invalid order status '{new_status}'.")

    order.status = clean_status
    if clean_status == "DELIVERED" and not order.delivered_at:
        order.delivered_at = datetime.now(timezone.utc)
    elif clean_status == "CANCELLED":
        for ln in list(order.items):
            if ln.status == "ORDERED":
                ln.status = "NEEDED"
                ln.online_order_id = None

    db.session.commit()
    return order


def attach_items_to_online_order(order_id: int, list_item_ids: list[int]) -> int:
    """Attach additional NEEDED/IN_CART shopping list items to an online order."""
    order = db.session.get(OnlineOrder, order_id)
    if not order:
        raise ShoppingServiceError("Online order not found.")
    if order.status in ("CANCELLED",):
        raise ShoppingServiceError("Cannot attach items to a cancelled order.")

    attached = 0
    for lid in list_item_ids:
        line = db.session.get(ShoppingListItem, int(lid))
        if line and line.status in ("NEEDED", "IN_CART"):
            line.online_order_id = order.id
            line.status = "ORDERED"
            attached += 1
    db.session.commit()
    return attached


def detach_item_from_online_order(list_item_id: int) -> ShoppingListItem:
    """Detach an ordered shopping list item and return it to NEEDED status."""
    line = db.session.get(ShoppingListItem, list_item_id)
    if not line:
        raise ShoppingServiceError("Shopping list item not found.")
    line.online_order_id = None
    if line.status == "ORDERED":
        line.status = "NEEDED"
    db.session.commit()
    return line


def receive_online_order_to_inventory(
    order_id: int,
    fallback_bin_id: int | None = None,
) -> dict:
    """Mark an online order DELIVERED and receive all attached stocked items into Inventory."""
    order = db.session.get(OnlineOrder, order_id)
    if not order:
        raise ShoppingServiceError("Online order not found.")
    if order.received_to_inventory:
        raise ShoppingServiceError("This online order has already been received into Inventory.")

    stocked_count = 0
    non_stocked_count = 0
    order_ref = order.order_number or f"#{order.id}"
    vendor_name = order.vendor_payee.name if order.vendor_payee else "Online"

    for line in list(order.items):
        if line.status == "PURCHASED":
            continue
        qty = (
            Decimal(str(line.purchased_quantity))
            if line.purchased_quantity is not None and line.purchased_quantity > 0
            else Decimal(str(line.planned_quantity))
        )
        line.purchased_quantity = qty

        item = line.item
        if item.is_stocked:
            target_bin_id = item.default_bin_id or fallback_bin_id
            if not target_bin_id:
                raise ShoppingServiceError(
                    f"Stocked item '{item.name}' has no default storage bin and no fallback bin was selected."
                )
            receive_stock(
                item_id=item.id,
                bin_id=target_bin_id,
                quantity=qty,
                unit_cost=line.unit_price,
                note=f"Online Order {order_ref} ({vendor_name})",
            )
            stocked_count += 1
        else:
            non_stocked_count += 1

        line.status = "PURCHASED"
        line.checked_at = datetime.now(timezone.utc)

    order.status = "DELIVERED"
    if not order.delivered_at:
        order.delivered_at = datetime.now(timezone.utc)
    order.received_to_inventory = True
    db.session.commit()

    return {
        "stocked_to_inventory": stocked_count,
        "completed_non_stocked": non_stocked_count,
    }


def record_online_order_finance(
    order_id: int,
    wallet_id: int,
    paid_amount: Decimal | float | str | None = None,
    wallet_amount: Decimal | float | str | None = None,
    shipping_category_id: int | None = None,
) -> int:
    """Create a category-grouped Finance expense (plus optional Shipping split) for an online order."""
    from app.models.finance import FinanceCategory, Wallet
    from app.services.finance_service import (
        create_transaction,
        sync_inventory_categories_to_finance,
    )

    order = db.session.get(OnlineOrder, order_id)
    if not order:
        raise ShoppingServiceError("Online order not found.")
    if order.linked_transaction_id:
        raise ShoppingServiceError("A finance transaction is already linked to this online order.")

    wallet = db.session.get(Wallet, wallet_id)
    if not wallet:
        raise ShoppingServiceError("Selected payment wallet not found.")

    sync_inventory_categories_to_finance()
    fallback_fin_cat = db.session.scalar(
        db.select(FinanceCategory).filter_by(type="EXPENSE").order_by(FinanceCategory.id.asc())
    )
    if not fallback_fin_cat:
        fallback_fin_cat = FinanceCategory(name="General Shopping", type="EXPENSE", color_code="#0d6efd")
        db.session.add(fallback_fin_cat)
        db.session.flush()

    grouped_splits: dict[int, dict] = {}
    items_total = Decimal("0.00")
    all_lines_priced = len(order.items) > 0

    for line in order.items:
        fin_cat = None
        if line.item.category_id:
            fin_cat = db.session.scalar(
                db.select(FinanceCategory).filter_by(inv_category_id=line.item.category_id)
            )
        fin_cat = fin_cat or fallback_fin_cat

        qty = Decimal(str(line.purchased_quantity or line.planned_quantity))
        if line.unit_price is not None and Decimal(str(line.unit_price)) > 0:
            line_amt = (qty * Decimal(str(line.unit_price))).quantize(Decimal("0.01"))
            items_total += line_amt
        else:
            line_amt = Decimal("0.00")
            all_lines_priced = False

        q_clean = int(qty) if qty % 1 == 0 else qty
        item_label = f"{line.item.name} ({q_clean} {line.item.unit.code})"
        if fin_cat.id not in grouped_splits:
            grouped_splits[fin_cat.id] = {"category_id": fin_cat.id, "amount": Decimal("0.00"), "items": []}
        grouped_splits[fin_cat.id]["amount"] += line_amt
        grouped_splits[fin_cat.id]["items"].append(item_label)

    splits_payload = [
        {
            "category_id": g["category_id"],
            "amount": g["amount"],
            "description": ", ".join(g["items"])[:255],
        }
        for g in grouped_splits.values()
        if g["amount"] > 0
    ]

    ship_cost = Decimal(str(order.shipping_cost or 0)).quantize(Decimal("0.01"))
    if ship_cost > 0:
        ship_cat = db.session.get(FinanceCategory, shipping_category_id) if shipping_category_id else None
        ship_cat = ship_cat or fallback_fin_cat
        carrier_part = f" ({order.carrier_payee.name})" if order.carrier_payee else ""
        splits_payload.append(
            {
                "category_id": ship_cat.id,
                "amount": ship_cost,
                "description": f"Shipping{carrier_part}"[:255],
            }
        )

    calc_total = (items_total + ship_cost).quantize(Decimal("0.01"))
    final_total = (
        Decimal(str(paid_amount)).quantize(Decimal("0.01"))
        if paid_amount is not None and str(paid_amount).strip() != "" and Decimal(str(paid_amount)) > 0
        else calc_total
    )
    if final_total <= 0:
        raise ShoppingServiceError("Please enter a paid amount or item unit prices to record a finance transaction.")

    # If no item splits had prices, assign single split to vendor default category or fallback
    if not splits_payload:
        vendor_cat_id = (
            order.vendor_payee.default_category_id
            if (order.vendor_payee and order.vendor_payee.default_category_id)
            else fallback_fin_cat.id
        )
        splits_payload = [
            {
                "category_id": vendor_cat_id,
                "amount": final_total,
                "description": f"Online Order {order.order_number or ('#' + str(order.id))}",
            }
        ]

    splits_sum = sum(Decimal(str(s["amount"])) for s in splits_payload)
    is_pending = (not all_lines_priced and len(order.items) > 0 and abs(splits_sum - final_total) > Decimal("0.01")) or (
        abs(splits_sum - final_total) > Decimal("0.01")
    )

    order_ref = order.order_number or f"#{order.id}"
    vendor_name = order.vendor_payee.name if order.vendor_payee else "Online"
    txn = create_transaction(
        transaction_type="EXPENSE",
        total_amount=final_total,
        currency_code=order.currency_code,
        transaction_date=order.order_date,
        source_wallet_id=wallet.id,
        payee_id=order.vendor_payee_id,
        description=f"Online Order {order_ref} — {vendor_name}"[:255],
        wallet_amount=wallet_amount,
        splits=splits_payload,
        is_pending_override=is_pending,
    )
    order.linked_transaction_id = txn.id
    db.session.commit()
    return txn.id


def delete_online_order(order_id: int) -> None:
    """Delete an online order, releasing any non-purchased items back to NEEDED."""
    order = db.session.get(OnlineOrder, order_id)
    if not order:
        raise ShoppingServiceError("Online order not found.")
    for ln in list(order.items):
        ln.online_order_id = None
        if ln.status == "ORDERED":
            ln.status = "NEEDED"
    db.session.delete(order)
    db.session.commit()
