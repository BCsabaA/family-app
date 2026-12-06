"""Inventory business logic and stock movement service layer (v10.3.0: Multi-UoM, Multi-Barcode, Opened status, Stocktake)."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from flask_login import current_user
from app.extensions import db
from app.models.inventory import (
    InventoryBatch,
    InventoryBin,
    InventoryItem,
    InventoryItemBarcode,
    InventoryItemUnit,
    InventoryStocktake,
    InventoryStocktakeLine,
    InventoryTransaction,
    InventoryUnit,
)


class InventoryServiceError(Exception):
    """Custom exception raised for invalid inventory operations."""


def _get_current_user_id() -> int | None:
    """Safely return current authenticated user ID or None."""
    if current_user and current_user.is_authenticated:
        return current_user.id
    return None


def _fmt_dec(val: Decimal) -> str:
    """Format Decimal cleanly without trailing zeroes (e.g. 6.0000 -> '6', 1.50 -> '1.5')."""
    norm = val.normalize()
    text = format(norm, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


# =====================================================================
# MULTI-UNIT (UoM) & MULTI-BARCODE HELPERS (v10.3.0)
# =====================================================================


def get_item_unit_options(item: InventoryItem) -> list[dict]:
    """Return ordered list of selectable units for an item: base unit (factor=1) + alternative units."""
    has_default_alt = any(au.is_default_receive for au in item.alt_units)
    opts = [
        {
            "unit_id": item.unit_id,
            "code": item.unit.code,
            "name": item.unit.name,
            "factor": float(Decimal("1")),
            "factor_str": "1",
            "allow_decimals": bool(item.unit.allow_decimals),
            "is_base": True,
            "is_default_receive": not has_default_alt,
            "is_default_display": False,
        }
    ]
    for au in item.alt_units:
        if au.unit is None:
            continue
        factor = Decimal(str(au.conversion_factor))
        opts.append(
            {
                "unit_id": au.unit_id,
                "code": au.unit.code,
                "name": au.unit.name,
                "factor": float(factor),
                "factor_str": _fmt_dec(factor),
                "allow_decimals": bool(au.unit.allow_decimals),
                "is_base": False,
                "is_default_receive": bool(au.is_default_receive),
                "is_default_display": bool(au.is_default_display),
            }
        )
    return opts


def convert_quantity_to_base(
    item: InventoryItem,
    quantity: Decimal | float | str,
    unit_id: int | None = None,
) -> tuple[Decimal, InventoryUnit, Decimal]:
    """Convert an input quantity in `unit_id` (or base unit) into base-unit quantity.

    Returns (base_qty, used_unit, conversion_factor).
    """
    raw_qty = Decimal(str(quantity))
    if unit_id is None or int(unit_id) == item.unit_id:
        if not item.unit.allow_decimals and raw_qty % 1 != 0:
            raise InventoryServiceError(f"Unit '{item.unit.code}' does not allow decimal quantities.")
        return raw_qty.quantize(Decimal("0.01")), item.unit, Decimal("1")

    alt = db.session.scalar(
        db.select(InventoryItemUnit).filter_by(item_id=item.id, unit_id=int(unit_id))
    )
    if not alt or not alt.unit:
        raise InventoryServiceError("Selected unit of measure is not configured for this item.")

    if not alt.unit.allow_decimals and raw_qty % 1 != 0:
        raise InventoryServiceError(f"Unit '{alt.unit.code}' does not allow decimal quantities.")

    factor = Decimal(str(alt.conversion_factor))
    base_qty = (raw_qty * factor).quantize(Decimal("0.01"))
    if not item.unit.allow_decimals and base_qty % 1 != 0:
        raise InventoryServiceError(
            f"Converted base quantity ({base_qty}) is not a whole number for base unit '{item.unit.code}'."
        )
    return base_qty, alt.unit, factor


def format_pack_breakdown(item: InventoryItem, base_quantity: Decimal | float | str) -> str | None:
    """Format a base-unit quantity using the preferred packaging unit (e.g. '2 pack + 2 pcs')."""
    qty = Decimal(str(base_quantity))
    if qty <= 0 or not item.alt_units:
        return None

    # Prefer explicit default display unit, else the largest unit with factor > 1
    preferred = next(
        (au for au in item.alt_units if au.is_default_display and Decimal(str(au.conversion_factor)) > 1),
        None,
    )
    if preferred is None:
        larger = [au for au in item.alt_units if Decimal(str(au.conversion_factor)) > 1]
        if not larger:
            return None
        preferred = max(larger, key=lambda au: Decimal(str(au.conversion_factor)))

    factor = Decimal(str(preferred.conversion_factor))
    if qty < factor:
        return None

    full_packs = int(qty // factor)
    remainder = (qty - (full_packs * factor)).quantize(Decimal("0.01"))
    if remainder == 0:
        return f"{full_packs} {preferred.unit.code}"
    return f"{full_packs} {preferred.unit.code} + {_fmt_dec(remainder)} {item.unit.code}"


def lookup_item_by_barcode(raw_barcode: str) -> dict | None:
    """Resolve a scanned/typed barcode (or legacy SKU) to item, unit, factor, and label."""
    code = (raw_barcode or "").strip()
    if not code:
        return None

    bc = db.session.scalar(
        db.select(InventoryItemBarcode).filter(InventoryItemBarcode.barcode == code)
    )
    if bc and bc.item and bc.item.is_active:
        item = bc.item
        target_unit_id = bc.unit_id or item.unit_id
        factor = Decimal("1")
        unit_code = item.unit.code
        if target_unit_id != item.unit_id:
            alt = db.session.scalar(
                db.select(InventoryItemUnit).filter_by(item_id=item.id, unit_id=target_unit_id)
            )
            if alt and alt.unit:
                factor = Decimal(str(alt.conversion_factor))
                unit_code = alt.unit.code
            else:
                target_unit_id = item.unit_id
        return {
            "item": item,
            "item_id": item.id,
            "item_name": item.name,
            "unit_id": target_unit_id,
            "unit_code": unit_code,
            "factor": float(factor),
            "barcode": bc.barcode,
            "label": bc.label or "",
            "default_bin_id": item.default_bin_id,
        }

    # Legacy SKU fallback
    item_sku = db.session.scalar(
        db.select(InventoryItem).filter(
            InventoryItem.sku == code,
            InventoryItem.is_active.is_(True),
        )
    )
    if item_sku:
        return {
            "item": item_sku,
            "item_id": item_sku.id,
            "item_name": item_sku.name,
            "unit_id": item_sku.default_receive_unit_id,
            "unit_code": item_sku.unit.code,
            "factor": 1.0,
            "barcode": item_sku.sku,
            "label": "SKU",
            "default_bin_id": item_sku.default_bin_id,
        }
    return None


def save_item_alt_unit(
    item_id: int,
    unit_id: int,
    conversion_factor: Decimal | float | str,
    is_default_receive: bool = False,
    is_default_display: bool = False,
) -> InventoryItemUnit:
    """Create or update an alternative unit of measure conversion for an item."""
    item = db.session.get(InventoryItem, item_id)
    if not item:
        raise InventoryServiceError("Catalog item not found.")
    unit = db.session.get(InventoryUnit, unit_id)
    if not unit:
        raise InventoryServiceError("Unit of measure not found.")
    if unit.id == item.unit_id:
        raise InventoryServiceError("Alternative unit must differ from the item's base unit.")

    factor = Decimal(str(conversion_factor))
    if factor <= 0:
        raise InventoryServiceError("Conversion factor must be greater than zero.")

    if is_default_receive:
        for existing_au in item.alt_units:
            existing_au.is_default_receive = False
    if is_default_display:
        for existing_au in item.alt_units:
            existing_au.is_default_display = False

    row = db.session.scalar(
        db.select(InventoryItemUnit).filter_by(item_id=item.id, unit_id=unit.id)
    )
    if row:
        row.conversion_factor = factor
        row.is_default_receive = is_default_receive
        row.is_default_display = is_default_display
    else:
        row = InventoryItemUnit(
            item_id=item.id,
            unit_id=unit.id,
            conversion_factor=factor,
            is_default_receive=is_default_receive,
            is_default_display=is_default_display,
        )
        db.session.add(row)

    db.session.commit()
    return row


def delete_item_alt_unit(item_id: int, item_unit_id: int) -> None:
    """Remove an alternative unit mapping from an item (detaching any barcode unit links)."""
    row = db.session.get(InventoryItemUnit, item_unit_id)
    if not row or row.item_id != item_id:
        raise InventoryServiceError("Alternative unit mapping not found.")

    # Reset any barcodes pointing to this alt unit back to base unit (None)
    linked_barcodes = db.session.scalars(
        db.select(InventoryItemBarcode).filter_by(item_id=item_id, unit_id=row.unit_id)
    ).all()
    for bc in linked_barcodes:
        bc.unit_id = None

    db.session.delete(row)
    db.session.commit()


def add_item_barcode(
    item_id: int,
    barcode: str,
    unit_id: int | None = None,
    label: str | None = None,
    is_primary: bool = False,
) -> InventoryItemBarcode:
    """Attach a unique barcode (optionally tied to a specific unit) to a catalog item."""
    item = db.session.get(InventoryItem, item_id)
    if not item:
        raise InventoryServiceError("Catalog item not found.")

    clean_code = (barcode or "").strip()[:64]
    if not clean_code:
        raise InventoryServiceError("Barcode value is required.")

    existing = db.session.scalar(
        db.select(InventoryItemBarcode).filter_by(barcode=clean_code)
    )
    if existing:
        raise InventoryServiceError(
            f"Barcode '{clean_code}' is already assigned to '{existing.item.name}'."
        )

    valid_unit_ids = {item.unit_id} | {au.unit_id for au in item.alt_units}
    resolved_unit_id = int(unit_id) if unit_id else item.unit_id
    if resolved_unit_id not in valid_unit_ids:
        raise InventoryServiceError("Barcode unit must be the item's base unit or one of its alternative units.")

    # First barcode automatically becomes primary
    effective_primary = bool(is_primary) or (len(item.barcodes) == 0)
    if effective_primary:
        for other in item.barcodes:
            other.is_primary = False

    bc = InventoryItemBarcode(
        barcode=clean_code,
        item_id=item.id,
        unit_id=resolved_unit_id,
        label=(label or "").strip()[:120] or None,
        is_primary=effective_primary,
    )
    db.session.add(bc)
    db.session.commit()
    return bc


def set_primary_barcode(item_id: int, barcode_id: int) -> InventoryItemBarcode:
    """Mark a specific barcode as the primary/default barcode for an item."""
    bc = db.session.get(InventoryItemBarcode, barcode_id)
    if not bc or bc.item_id != item_id:
        raise InventoryServiceError("Barcode not found.")

    for other in bc.item.barcodes:
        other.is_primary = (other.id == bc.id)
    db.session.commit()
    return bc


def delete_item_barcode(item_id: int, barcode_id: int) -> None:
    """Delete a barcode from an item, promoting the next remaining barcode if it was primary."""
    bc = db.session.get(InventoryItemBarcode, barcode_id)
    if not bc or bc.item_id != item_id:
        raise InventoryServiceError("Barcode not found.")

    was_primary = bc.is_primary
    db.session.delete(bc)
    db.session.flush()

    if was_primary:
        next_bc = db.session.scalar(
            db.select(InventoryItemBarcode)
            .filter_by(item_id=item_id)
            .order_by(InventoryItemBarcode.id.asc())
        )
        if next_bc:
            next_bc.is_primary = True
    db.session.commit()


# =====================================================================
# CORE STOCK MOVEMENTS (RECEIPT, ISSUE, TRANSFER, OPEN, ADJUST, SPLIT)
# =====================================================================


def _append_unit_note(note: str | None, raw_qty: Decimal, used_unit: InventoryUnit, base_qty: Decimal, base_unit: InventoryUnit) -> str | None:
    """Annotate transaction note when an alternative unit was converted to base units."""
    if used_unit.id == base_unit.id:
        return note
    tag = f"[{_fmt_dec(raw_qty)} {used_unit.code} -> {_fmt_dec(base_qty)} {base_unit.code}]"
    combined = f"{note} {tag}".strip() if note else tag
    return combined[:255]


def receive_stock(
    item_id: int,
    bin_id: int,
    quantity: Decimal | float | str,
    batch_code: str | None = None,
    expiration_date: date | None = None,
    unit_cost: Decimal | float | str | None = None,
    note: str | None = None,
    unit_id: int | None = None,
    is_opened: bool = False,
) -> InventoryBatch:
    """Receive stock (Receipt): converts optional alternative unit to base unit and merges matching batch."""
    item = db.session.get(InventoryItem, item_id)
    if not item or not item.is_active:
        raise InventoryServiceError("Item not found or inactive.")
    if not item.is_stocked:
        raise InventoryServiceError(
            f"Item '{item.name}' is marked as non-stocked (shopping-only) and cannot be received into inventory bins."
        )

    bin_obj = db.session.get(InventoryBin, bin_id)
    if not bin_obj or not bin_obj.is_active:
        raise InventoryServiceError("Storage bin not found or inactive.")

    raw_qty = Decimal(str(quantity))
    if raw_qty <= 0:
        raise InventoryServiceError("Receipt quantity must be greater than zero.")

    qty, used_unit, _factor = convert_quantity_to_base(item, raw_qty, unit_id=unit_id)
    clean_batch_code = batch_code.strip() if batch_code else None
    opened_flag = bool(is_opened)

    stmt = db.select(InventoryBatch).filter_by(
        item_id=item_id,
        bin_id=bin_id,
        is_opened=opened_flag,
    )
    stmt = stmt.filter_by(batch_code=clean_batch_code) if clean_batch_code else stmt.filter(InventoryBatch.batch_code.is_(None))
    stmt = stmt.filter_by(expiration_date=expiration_date) if expiration_date else stmt.filter(InventoryBatch.expiration_date.is_(None))

    batch = db.session.scalar(stmt)
    if batch:
        batch.quantity = Decimal(str(batch.quantity)) + qty
        if unit_cost is not None:
            batch.unit_cost = Decimal(str(unit_cost))
    else:
        batch = InventoryBatch(
            item_id=item_id,
            bin_id=bin_id,
            batch_code=clean_batch_code,
            expiration_date=expiration_date,
            is_opened=opened_flag,
            opened_at=datetime.now(timezone.utc) if opened_flag else None,
            quantity=qty,
            unit_cost=Decimal(str(unit_cost)) if unit_cost is not None else None,
            received_at=datetime.now(timezone.utc),
        )
        db.session.add(batch)

    db.session.flush()

    tx_note = _append_unit_note(note, raw_qty, used_unit, qty, item.unit)
    tx = InventoryTransaction(
        item_id=item_id,
        batch_id=batch.id,
        from_bin_id=None,
        to_bin_id=bin_id,
        user_id=_get_current_user_id(),
        movement_type="RECEIPT",
        quantity=qty,
        note=tx_note,
    )
    db.session.add(tx)
    db.session.commit()
    return batch


def issue_stock(
    batch_id: int,
    quantity: Decimal | float | str,
    note: str | None = None,
    movement_type: str = "ISSUE",
    unit_id: int | None = None,
) -> InventoryBatch | None:
    """Issue or scrap stock: converts optional unit to base unit and subtracts from batch."""
    batch = db.session.get(InventoryBatch, batch_id)
    if not batch:
        raise InventoryServiceError("Stock batch not found.")

    raw_qty = Decimal(str(quantity))
    if raw_qty <= 0:
        raise InventoryServiceError("Issue quantity must be greater than zero.")

    qty, used_unit, _factor = convert_quantity_to_base(batch.item, raw_qty, unit_id=unit_id)

    if Decimal(str(batch.quantity)) < qty:
        raise InventoryServiceError(
            f"Insufficient stock in batch. Requested: {qty}, Available: {batch.quantity}"
        )

    from_bin_id = batch.bin_id
    batch.quantity = Decimal(str(batch.quantity)) - qty

    tx_note = _append_unit_note(note, raw_qty, used_unit, qty, batch.item.unit)
    tx = InventoryTransaction(
        item_id=batch.item_id,
        batch_id=batch.id,
        from_bin_id=from_bin_id,
        to_bin_id=None,
        user_id=_get_current_user_id(),
        movement_type=movement_type.upper(),
        quantity=qty,
        note=tx_note,
    )
    db.session.add(tx)

    remaining_batch = batch
    if batch.quantity == 0:
        db.session.delete(batch)
        remaining_batch = None

    db.session.commit()
    return remaining_batch


def transfer_stock(
    batch_id: int,
    target_bin_id: int,
    quantity: Decimal | float | str,
    note: str | None = None,
    unit_id: int | None = None,
) -> tuple[InventoryBatch | None, InventoryBatch]:
    """Transfer stock between bins while preserving opened status, expiration date, and LOT."""
    source_batch = db.session.get(InventoryBatch, batch_id)
    if not source_batch:
        raise InventoryServiceError("Source stock batch not found.")

    target_bin = db.session.get(InventoryBin, target_bin_id)
    if not target_bin or not target_bin.is_active:
        raise InventoryServiceError("Target storage bin not found or inactive.")

    if source_batch.bin_id == target_bin_id:
        raise InventoryServiceError("Source and target bins must be different.")

    raw_qty = Decimal(str(quantity))
    if raw_qty <= 0:
        raise InventoryServiceError("Transfer quantity must be greater than zero.")

    qty, used_unit, _factor = convert_quantity_to_base(source_batch.item, raw_qty, unit_id=unit_id)

    if Decimal(str(source_batch.quantity)) < qty:
        raise InventoryServiceError(
            f"Insufficient stock for transfer. Requested: {qty}, Available: {source_batch.quantity}"
        )

    from_bin_id = source_batch.bin_id
    source_batch.quantity = Decimal(str(source_batch.quantity)) - qty

    stmt = db.select(InventoryBatch).filter_by(
        item_id=source_batch.item_id,
        bin_id=target_bin_id,
        is_opened=source_batch.is_opened,
    )
    stmt = stmt.filter_by(batch_code=source_batch.batch_code) if source_batch.batch_code else stmt.filter(InventoryBatch.batch_code.is_(None))
    stmt = stmt.filter_by(expiration_date=source_batch.expiration_date) if source_batch.expiration_date else stmt.filter(InventoryBatch.expiration_date.is_(None))

    target_batch = db.session.scalar(stmt)
    if target_batch:
        target_batch.quantity = Decimal(str(target_batch.quantity)) + qty
    else:
        target_batch = InventoryBatch(
            item_id=source_batch.item_id,
            bin_id=target_bin_id,
            batch_code=source_batch.batch_code,
            expiration_date=source_batch.expiration_date,
            is_opened=source_batch.is_opened,
            opened_at=source_batch.opened_at,
            quantity=qty,
            unit_cost=source_batch.unit_cost,
            received_at=datetime.now(timezone.utc),
        )
        db.session.add(target_batch)

    db.session.flush()

    tx_note = _append_unit_note(note, raw_qty, used_unit, qty, source_batch.item.unit)
    tx = InventoryTransaction(
        item_id=source_batch.item_id,
        batch_id=target_batch.id,
        from_bin_id=from_bin_id,
        to_bin_id=target_bin_id,
        user_id=_get_current_user_id(),
        movement_type="TRANSFER",
        quantity=qty,
        note=tx_note,
    )
    db.session.add(tx)

    remaining_source = source_batch
    if source_batch.quantity == 0:
        db.session.delete(source_batch)
        remaining_source = None

    db.session.commit()
    return remaining_source, target_batch


def open_stock(
    batch_id: int,
    quantity: Decimal | float | str,
    unit_id: int | None = None,
    target_bin_id: int | None = None,
    new_expiration_date: date | None = None,
    note: str | None = None,
) -> tuple[InventoryBatch | None, InventoryBatch]:
    """Mark a quantity from an unopened batch as OPENED, optionally moving bins and updating expiry (v10.3.0)."""
    source = db.session.get(InventoryBatch, batch_id)
    if not source:
        raise InventoryServiceError("Stock batch not found.")
    if source.is_opened:
        raise InventoryServiceError("This batch is already marked as opened.")

    raw_qty = Decimal(str(quantity))
    if raw_qty <= 0:
        raise InventoryServiceError("Quantity to open must be greater than zero.")

    qty, used_unit, _factor = convert_quantity_to_base(source.item, raw_qty, unit_id=unit_id)
    src_qty = Decimal(str(source.quantity))
    if qty > src_qty:
        raise InventoryServiceError(
            f"Insufficient stock to open. Requested: {qty}, Available: {src_qty}"
        )

    final_bin_id = int(target_bin_id) if target_bin_id else source.bin_id
    target_bin = db.session.get(InventoryBin, final_bin_id)
    if not target_bin or not target_bin.is_active:
        raise InventoryServiceError("Target storage bin not found or inactive.")

    final_exp = new_expiration_date if new_expiration_date is not None else source.expiration_date
    from_bin_id = source.bin_id
    source.quantity = src_qty - qty

    # Find or create matching opened batch in target bin
    stmt = db.select(InventoryBatch).filter_by(
        item_id=source.item_id,
        bin_id=final_bin_id,
        is_opened=True,
    )
    stmt = stmt.filter_by(batch_code=source.batch_code) if source.batch_code else stmt.filter(InventoryBatch.batch_code.is_(None))
    stmt = stmt.filter_by(expiration_date=final_exp) if final_exp else stmt.filter(InventoryBatch.expiration_date.is_(None))

    now_utc = datetime.now(timezone.utc)
    opened_batch = db.session.scalar(stmt)
    if opened_batch:
        opened_batch.quantity = Decimal(str(opened_batch.quantity)) + qty
        if not opened_batch.opened_at:
            opened_batch.opened_at = now_utc
    else:
        opened_batch = InventoryBatch(
            item_id=source.item_id,
            bin_id=final_bin_id,
            batch_code=source.batch_code,
            expiration_date=final_exp,
            is_opened=True,
            opened_at=now_utc,
            quantity=qty,
            unit_cost=source.unit_cost,
            received_at=now_utc,
        )
        db.session.add(opened_batch)

    db.session.flush()

    tx_note = _append_unit_note(note, raw_qty, used_unit, qty, source.item.unit)
    tx = InventoryTransaction(
        item_id=source.item_id,
        batch_id=opened_batch.id,
        from_bin_id=from_bin_id,
        to_bin_id=final_bin_id,
        user_id=_get_current_user_id(),
        movement_type="OPEN",
        quantity=qty,
        note=tx_note or "Opened package",
    )
    db.session.add(tx)

    remaining_source = source
    if source.quantity == 0:
        db.session.delete(source)
        remaining_source = None

    db.session.commit()
    return remaining_source, opened_batch


def adjust_stock(
    batch_id: int,
    new_quantity: Decimal | float | str,
    note: str | None = None,
) -> InventoryBatch | None:
    """Adjust stock (Inventory count adjustment): sets batch quantity directly."""
    batch = db.session.get(InventoryBatch, batch_id)
    if not batch:
        raise InventoryServiceError("Stock batch not found.")

    new_qty = Decimal(str(new_quantity))
    if new_qty < 0:
        raise InventoryServiceError("Adjusted quantity cannot be negative.")

    if not batch.item.unit.allow_decimals and new_qty % 1 != 0:
        raise InventoryServiceError(f"Unit '{batch.item.unit.code}' does not allow decimal quantities.")

    delta = new_qty - Decimal(str(batch.quantity))
    if delta == 0:
        return batch

    batch.quantity = new_qty
    tx = InventoryTransaction(
        item_id=batch.item_id,
        batch_id=batch.id,
        from_bin_id=batch.bin_id if delta < 0 else None,
        to_bin_id=batch.bin_id if delta > 0 else None,
        user_id=_get_current_user_id(),
        movement_type="ADJUST",
        quantity=abs(delta),
        note=note,
    )
    db.session.add(tx)

    remaining_batch = batch
    if batch.quantity == 0:
        db.session.delete(batch)
        remaining_batch = None

    db.session.commit()
    return remaining_batch


def get_item_stock_totals() -> dict[int, Decimal]:
    """Return a mapping of {item_id: total_quantity} summed across all active batches."""
    rows = db.session.execute(
        db.select(
            InventoryBatch.item_id,
            db.func.coalesce(db.func.sum(InventoryBatch.quantity), 0),
        ).group_by(InventoryBatch.item_id)
    ).all()
    return {item_id: Decimal(str(total)) for item_id, total in rows}


def get_low_stock_alerts() -> list[dict]:
    """Return active catalog items with min_quantity > 0 where total stock <= min_quantity."""
    totals = get_item_stock_totals()
    items = db.session.scalars(
        db.select(InventoryItem)
        .filter(
            InventoryItem.is_active.is_(True),
            InventoryItem.is_stocked.is_(True),
            InventoryItem.min_quantity > 0,
        )
        .order_by(InventoryItem.name.asc())
    ).all()

    alerts = []
    for item in items:
        current_qty = totals.get(item.id, Decimal("0.00"))
        min_qty = Decimal(str(item.min_quantity))
        if current_qty <= min_qty:
            alerts.append(
                {
                    "item": item,
                    "current_quantity": current_qty,
                    "min_quantity": min_qty,
                    "shortage": min_qty - current_qty,
                }
            )
    return alerts


def get_expiry_alert_days() -> int:
    """Return global expiry alert lead days from SystemSetting or app Config (default 14)."""
    from flask import current_app
    from app.models.application import SystemSetting

    setting = db.session.get(SystemSetting, "expiry_alert_days")
    if setting and str(setting.value).strip().isdigit():
        return int(setting.value)
    return int(current_app.config.get("EXPIRY_ALERT_DAYS", 14))


def set_expiry_alert_days(days: int) -> int:
    """Persist global expiry alert lead days in SystemSetting."""
    from app.models.application import SystemSetting

    clean_days = max(0, min(int(days), 3650))
    setting = db.session.get(SystemSetting, "expiry_alert_days")
    if setting:
        setting.value = str(clean_days)
    else:
        db.session.add(SystemSetting(key="expiry_alert_days", value=str(clean_days)))
    db.session.commit()
    return clean_days


def edit_batch(
    batch_id: int,
    expiration_date: date | None = None,
    batch_code: str | None = None,
    unit_cost: Decimal | float | str | None = None,
) -> InventoryBatch:
    """Update a batch's expiration date / LOT / unit cost, auto-merging identical batches (same is_opened)."""
    batch = db.session.get(InventoryBatch, batch_id)
    if not batch:
        raise InventoryServiceError("Stock batch not found.")

    clean_code = batch_code.strip()[:64] if batch_code and batch_code.strip() else None
    clean_cost = (
        Decimal(str(unit_cost))
        if unit_cost is not None and str(unit_cost).strip() != ""
        else batch.unit_cost
    )

    stmt = db.select(InventoryBatch).filter(
        InventoryBatch.item_id == batch.item_id,
        InventoryBatch.bin_id == batch.bin_id,
        InventoryBatch.is_opened == batch.is_opened,
        InventoryBatch.id != batch.id,
    )
    stmt = stmt.filter_by(batch_code=clean_code) if clean_code else stmt.filter(InventoryBatch.batch_code.is_(None))
    stmt = stmt.filter_by(expiration_date=expiration_date) if expiration_date else stmt.filter(InventoryBatch.expiration_date.is_(None))

    duplicate = db.session.scalar(stmt)
    if duplicate:
        duplicate.quantity = Decimal(str(duplicate.quantity)) + Decimal(str(batch.quantity))
        if clean_cost is not None:
            duplicate.unit_cost = clean_cost
        db.session.delete(batch)
        db.session.commit()
        return duplicate

    batch.expiration_date = expiration_date
    batch.batch_code = clean_code
    batch.unit_cost = clean_cost
    db.session.commit()
    return batch


def split_batch(
    batch_id: int,
    split_quantity: Decimal | float | str,
    new_expiration_date: date | None = None,
    new_batch_code: str | None = None,
) -> tuple[InventoryBatch, InventoryBatch]:
    """Split `split_quantity` off an existing batch into a separate batch preserving is_opened."""
    source = db.session.get(InventoryBatch, batch_id)
    if not source:
        raise InventoryServiceError("Source stock batch not found.")

    qty = Decimal(str(split_quantity))
    src_qty = Decimal(str(source.quantity))
    if qty <= 0 or qty >= src_qty:
        raise InventoryServiceError(
            f"Split quantity must be between 0 and {src_qty} {source.item.unit.code}."
        )

    if not source.item.unit.allow_decimals and qty % 1 != 0:
        raise InventoryServiceError(f"Unit '{source.item.unit.code}' does not allow decimal quantities.")

    clean_code = (
        new_batch_code.strip()[:64]
        if new_batch_code is not None and new_batch_code.strip()
        else source.batch_code
    )

    source.quantity = src_qty - qty

    stmt = db.select(InventoryBatch).filter(
        InventoryBatch.item_id == source.item_id,
        InventoryBatch.bin_id == source.bin_id,
        InventoryBatch.is_opened == source.is_opened,
        InventoryBatch.id != source.id,
    )
    stmt = stmt.filter_by(batch_code=clean_code) if clean_code else stmt.filter(InventoryBatch.batch_code.is_(None))
    stmt = stmt.filter_by(expiration_date=new_expiration_date) if new_expiration_date else stmt.filter(InventoryBatch.expiration_date.is_(None))

    target = db.session.scalar(stmt)
    if target:
        target.quantity = Decimal(str(target.quantity)) + qty
    else:
        target = InventoryBatch(
            item_id=source.item_id,
            bin_id=source.bin_id,
            batch_code=clean_code,
            expiration_date=new_expiration_date,
            is_opened=source.is_opened,
            opened_at=source.opened_at,
            quantity=qty,
            unit_cost=source.unit_cost,
            received_at=datetime.now(timezone.utc),
        )
        db.session.add(target)

    db.session.commit()
    return source, target


def get_expiring_batches(days_ahead: int | None = None) -> list[dict]:
    """Return active batches that are already expired or expiring within `days_ahead` days (FEFO)."""
    eff_days = get_expiry_alert_days() if days_ahead is None else int(days_ahead)
    today = date.today()
    cutoff = today + timedelta(days=eff_days)

    batches = db.session.scalars(
        db.select(InventoryBatch)
        .filter(
            InventoryBatch.expiration_date.is_not(None),
            InventoryBatch.expiration_date <= cutoff,
            InventoryBatch.quantity > 0,
        )
        .order_by(InventoryBatch.expiration_date.asc(), InventoryBatch.id.asc())
    ).all()

    results = []
    for batch in batches:
        days_left = (batch.expiration_date - today).days
        results.append(
            {
                "batch": batch,
                "days_left": days_left,
                "status": "EXPIRED" if days_left < 0 else "EXPIRING_SOON",
            }
        )
    return results


# =====================================================================
# BIN STOCKTAKE (PHYSICAL INVENTORY COUNT & RECONCILIATION — v10.3.0)
# =====================================================================


def get_bin_book_quantities(bin_id: int) -> dict[int, Decimal]:
    """Return {item_id: total_book_quantity} currently stored in `bin_id`."""
    rows = db.session.execute(
        db.select(
            InventoryBatch.item_id,
            db.func.coalesce(db.func.sum(InventoryBatch.quantity), 0),
        )
        .filter(InventoryBatch.bin_id == bin_id, InventoryBatch.quantity > 0)
        .group_by(InventoryBatch.item_id)
    ).all()
    return {item_id: Decimal(str(total)) for item_id, total in rows}


def get_bin_book_batches(bin_id: int) -> dict[tuple[int, date | None], Decimal]:
    """Return {(item_id, expiration_date): total_book_quantity} (legacy 2-tuple signature)."""
    rows = db.session.execute(
        db.select(
            InventoryBatch.item_id,
            InventoryBatch.expiration_date,
            db.func.coalesce(db.func.sum(InventoryBatch.quantity), 0),
        )
        .filter(InventoryBatch.bin_id == bin_id, InventoryBatch.quantity > 0)
        .group_by(InventoryBatch.item_id, InventoryBatch.expiration_date)
    ).all()
    return {(item_id, exp_date): Decimal(str(total)) for item_id, exp_date, total in rows}


def get_bin_book_batch_states(bin_id: int) -> dict[tuple[int, date | None, bool], Decimal]:
    """Return {(item_id, expiration_date, is_opened): total_book_quantity} currently stored in `bin_id` (v10.3.0)."""
    rows = db.session.execute(
        db.select(
            InventoryBatch.item_id,
            InventoryBatch.expiration_date,
            InventoryBatch.is_opened,
            db.func.coalesce(db.func.sum(InventoryBatch.quantity), 0),
        )
        .filter(InventoryBatch.bin_id == bin_id, InventoryBatch.quantity > 0)
        .group_by(InventoryBatch.item_id, InventoryBatch.expiration_date, InventoryBatch.is_opened)
    ).all()
    return {
        (item_id, exp_date, bool(is_opened)): Decimal(str(total))
        for item_id, exp_date, is_opened, total in rows
    }


def start_or_get_open_stocktake(bin_id: int, note: str | None = None) -> InventoryStocktake:
    """Return an existing OPEN stocktake for `bin_id` or create a new one."""
    bin_obj = db.session.get(InventoryBin, bin_id)
    if not bin_obj or not bin_obj.is_active:
        raise InventoryServiceError("Storage bin not found or inactive.")

    existing = db.session.scalar(
        db.select(InventoryStocktake).filter_by(bin_id=bin_id, status="OPEN")
    )
    if existing:
        return existing

    session_obj = InventoryStocktake(
        bin_id=bin_id,
        status="OPEN",
        note=(note or "").strip()[:255] or None,
        created_by_id=_get_current_user_id(),
    )
    db.session.add(session_obj)
    db.session.commit()
    return session_obj


def record_stocktake_line(
    stocktake_id: int,
    item_id: int,
    counted_quantity: Decimal | float | str,
    mode: str = "set",
    note: str | None = None,
    expiration_date: date | None = None,
    is_opened: bool = False,
    unit_id: int | None = None,
) -> InventoryStocktakeLine:
    """Record or update a counted (item, expiration_date, is_opened) entry with optional unit conversion (v10.3.0)."""
    stocktake = db.session.get(InventoryStocktake, stocktake_id)
    if not stocktake or stocktake.status != "OPEN":
        raise InventoryServiceError("Open stocktake session not found.")

    item = db.session.get(InventoryItem, item_id)
    if not item or not item.is_active:
        raise InventoryServiceError("Catalog item not found or inactive.")

    if not item.is_stocked:
        item.is_stocked = True

    raw_qty = Decimal(str(counted_quantity))
    if raw_qty < 0:
        raise InventoryServiceError("Counted quantity cannot be negative.")

    qty, used_unit, _factor = convert_quantity_to_base(item, raw_qty, unit_id=unit_id)
    opened_flag = bool(is_opened)

    stmt = db.select(InventoryStocktakeLine).filter_by(
        stocktake_id=stocktake.id,
        item_id=item.id,
        is_opened=opened_flag,
    )
    stmt = stmt.filter_by(expiration_date=expiration_date) if expiration_date else stmt.filter(InventoryStocktakeLine.expiration_date.is_(None))

    line = db.session.scalar(stmt)
    clean_note = _append_unit_note((note or "").strip() or None, raw_qty, used_unit, qty, item.unit)

    if line:
        if mode == "add":
            line.counted_quantity = Decimal(str(line.counted_quantity)) + qty
        else:
            line.counted_quantity = qty
        if clean_note:
            line.note = clean_note
    else:
        line = InventoryStocktakeLine(
            stocktake_id=stocktake.id,
            item_id=item.id,
            expiration_date=expiration_date,
            is_opened=opened_flag,
            counted_quantity=qty,
            note=clean_note,
        )
        db.session.add(line)

    db.session.commit()
    return line


def remove_stocktake_line(line_id: int) -> None:
    """Remove a counted line from an OPEN stocktake session."""
    line = db.session.get(InventoryStocktakeLine, line_id)
    if not line or line.stocktake.status != "OPEN":
        raise InventoryServiceError("Stocktake line not found or session already closed.")
    db.session.delete(line)
    db.session.commit()


def complete_stocktake(stocktake_id: int) -> dict[str, int]:
    """Finalize an OPEN stocktake and reconcile each (item_id, expiration_date, is_opened) triple (v10.3.0)."""
    stocktake = db.session.get(InventoryStocktake, stocktake_id)
    if not stocktake or stocktake.status != "OPEN":
        raise InventoryServiceError("Open stocktake session not found.")

    bin_id = stocktake.bin_id
    book_map = get_bin_book_batch_states(bin_id)
    counted_map: dict[tuple[int, date | None, bool], Decimal] = {
        (line.item_id, line.expiration_date, bool(line.is_opened)): Decimal(str(line.counted_quantity))
        for line in stocktake.lines
    }

    all_keys = sorted(
        set(book_map.keys()) | set(counted_map.keys()),
        key=lambda k: (k[0], k[1] or date.max, 1 if k[2] else 0),
    )
    plus_tx_count = 0
    minus_tx_count = 0
    user_id = _get_current_user_id()

    for item_id, exp_date, opened_flag in all_keys:
        book_qty = book_map.get((item_id, exp_date, opened_flag), Decimal("0.00"))
        counted_qty = counted_map.get((item_id, exp_date, opened_flag), Decimal("0.00"))
        delta = counted_qty - book_qty
        exp_label = f" [exp: {exp_date.isoformat()}]" if exp_date else ""
        open_label = " [OPENED]" if opened_flag else ""

        if delta == 0:
            continue

        b_stmt = db.select(InventoryBatch).filter_by(
            item_id=item_id,
            bin_id=bin_id,
            is_opened=opened_flag,
        )
        b_stmt = b_stmt.filter_by(expiration_date=exp_date) if exp_date else b_stmt.filter(InventoryBatch.expiration_date.is_(None))

        if delta > 0:
            target_batch = db.session.scalar(b_stmt.order_by(InventoryBatch.id.desc()))
            if target_batch:
                target_batch.quantity = Decimal(str(target_batch.quantity)) + delta
            else:
                now_utc = datetime.now(timezone.utc)
                target_batch = InventoryBatch(
                    item_id=item_id,
                    bin_id=bin_id,
                    batch_code=f"ST-{stocktake.id}",
                    expiration_date=exp_date,
                    is_opened=opened_flag,
                    opened_at=now_utc if opened_flag else None,
                    quantity=delta,
                    received_at=now_utc,
                )
                db.session.add(target_batch)
            db.session.flush()

            tx_plus = InventoryTransaction(
                item_id=item_id,
                batch_id=target_batch.id,
                from_bin_id=None,
                to_bin_id=bin_id,
                user_id=user_id,
                movement_type="ADJUST",
                quantity=delta,
                note=f"Stocktake #{stocktake.id}{exp_label}{open_label} (+) surplus (book {book_qty} -> counted {counted_qty})",
            )
            db.session.add(tx_plus)
            plus_tx_count += 1
        else:
            remaining_to_deduct = abs(delta)
            batches = db.session.scalars(b_stmt.order_by(InventoryBatch.id.asc())).all()
            last_batch_id = batches[0].id if batches else None
            for b in batches:
                if remaining_to_deduct <= 0:
                    break
                b_qty = Decimal(str(b.quantity))
                if b_qty <= remaining_to_deduct:
                    remaining_to_deduct -= b_qty
                    db.session.delete(b)
                else:
                    b.quantity = b_qty - remaining_to_deduct
                    last_batch_id = b.id
                    remaining_to_deduct = Decimal("0.00")

            db.session.flush()
            tx_minus = InventoryTransaction(
                item_id=item_id,
                batch_id=last_batch_id if (last_batch_id and db.session.get(InventoryBatch, last_batch_id)) else None,
                from_bin_id=bin_id,
                to_bin_id=None,
                user_id=user_id,
                movement_type="ADJUST",
                quantity=abs(delta),
                note=f"Stocktake #{stocktake.id}{exp_label}{open_label} (-) shortage (book {book_qty} -> counted {counted_qty})",
            )
            db.session.add(tx_minus)
            minus_tx_count += 1

    stocktake.status = "COMPLETED"
    stocktake.completed_at = datetime.now(timezone.utc)
    db.session.commit()
    return {"plus_transactions": plus_tx_count, "minus_transactions": minus_tx_count}
