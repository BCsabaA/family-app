"""Inventory business logic and stock movement service layer."""
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal
from flask_login import current_user
from sqlalchemy.exc import IntegrityError
from app.extensions import db
from app.models.inventory import (
    InventoryBatch,
    InventoryBin,
    InventoryItem,
    InventoryStocktake,
    InventoryStocktakeLine,
    InventoryTransaction,
)


class InventoryServiceError(Exception):
    """Custom exception raised for invalid inventory operations."""
    pass


def _get_current_user_id() -> int | None:
    """Safely return current authenticated user ID or None."""
    if current_user and current_user.is_authenticated:
        return current_user.id
    return None


def receive_stock(
    item_id: int,
    bin_id: int,
    quantity: Decimal | float | str,
    batch_code: str | None = None,
    expiration_date: date | None = None,
    unit_cost: Decimal | float | str | None = None,
    note: str | None = None,
) -> InventoryBatch:
    """Receive stock (Receipt): add quantity to an existing matching batch or create a new one."""
    item = db.session.get(InventoryItem, item_id)
    if not item or not item.is_active:
        raise InventoryServiceError("Item not found or inactive.")
    if not item.is_stocked:
        raise InventoryServiceError(f"Item '{item.name}' is marked as non-stocked (shopping-only) and cannot be received into inventory bins.")

    bin_obj = db.session.get(InventoryBin, bin_id)
    if not bin_obj or not bin_obj.is_active:
        raise InventoryServiceError("Storage bin not found or inactive.")

    qty = Decimal(str(quantity))
    if qty <= 0:
        raise InventoryServiceError("Receipt quantity must be greater than zero.")

    if not item.unit.allow_decimals and qty % 1 != 0:
        raise InventoryServiceError(f"Unit '{item.unit.code}' does not allow decimal quantities.")

    clean_batch_code = batch_code.strip() if batch_code else None

    # Try to find an existing active batch in the same bin with the same batch_code and expiration date
    stmt = db.select(InventoryBatch).filter_by(item_id=item_id, bin_id=bin_id)
    if clean_batch_code:
        stmt = stmt.filter_by(batch_code=clean_batch_code)
    else:
        stmt = stmt.filter(InventoryBatch.batch_code.is_(None))

    if expiration_date:
        stmt = stmt.filter_by(expiration_date=expiration_date)
    else:
        stmt = stmt.filter(InventoryBatch.expiration_date.is_(None))

    batch = db.session.scalar(stmt)

    if batch:
        batch.quantity += qty
        if unit_cost is not None:
            batch.unit_cost = Decimal(str(unit_cost))
    else:
        batch = InventoryBatch(
            item_id=item_id,
            bin_id=bin_id,
            batch_code=clean_batch_code,
            expiration_date=expiration_date,
            quantity=qty,
            unit_cost=Decimal(str(unit_cost)) if unit_cost is not None else None,
            received_at=datetime.now(timezone.utc),
        )
        db.session.add(batch)

    db.session.flush()  # Assign batch.id

    # Audit log transaction
    tx = InventoryTransaction(
        item_id=item_id,
        batch_id=batch.id,
        from_bin_id=None,
        to_bin_id=bin_id,
        user_id=_get_current_user_id(),
        movement_type="RECEIPT",
        quantity=qty,
        note=note,
    )
    db.session.add(tx)
    db.session.commit()
    return batch


def issue_stock(
    batch_id: int,
    quantity: Decimal | float | str,
    note: str | None = None,
    movement_type: str = "ISSUE",
) -> InventoryBatch | None:
    """Issue or scrap stock: subtract quantity from a specific batch. Deletes batch if quantity reaches zero."""
    batch = db.session.get(InventoryBatch, batch_id)
    if not batch:
        raise InventoryServiceError("Stock batch not found.")

    qty = Decimal(str(quantity))
    if qty <= 0:
        raise InventoryServiceError("Issue quantity must be greater than zero.")

    if not batch.item.unit.allow_decimals and qty % 1 != 0:
        raise InventoryServiceError(f"Unit '{batch.item.unit.code}' does not allow decimal quantities.")

    if batch.quantity < qty:
        raise InventoryServiceError(
            f"Insufficient stock in batch. Requested: {qty}, Available: {batch.quantity}"
        )

    from_bin_id = batch.bin_id
    batch.quantity -= qty

    tx = InventoryTransaction(
        item_id=batch.item_id,
        batch_id=batch.id,
        from_bin_id=from_bin_id,
        to_bin_id=None,
        user_id=_get_current_user_id(),
        movement_type=movement_type.upper(),  # 'ISSUE' or 'SCRAP'
        quantity=qty,
        note=note,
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
) -> tuple[InventoryBatch | None, InventoryBatch]:
    """Transfer stock between bins: subtracts from source batch and adds to a target batch in target bin."""
    source_batch = db.session.get(InventoryBatch, batch_id)
    if not source_batch:
        raise InventoryServiceError("Source stock batch not found.")

    target_bin = db.session.get(InventoryBin, target_bin_id)
    if not target_bin or not target_bin.is_active:
        raise InventoryServiceError("Target storage bin not found or inactive.")

    if source_batch.bin_id == target_bin_id:
        raise InventoryServiceError("Source and target bins must be different.")

    qty = Decimal(str(quantity))
    if qty <= 0:
        raise InventoryServiceError("Transfer quantity must be greater than zero.")

    if not source_batch.item.unit.allow_decimals and qty % 1 != 0:
        raise InventoryServiceError(f"Unit '{source_batch.item.unit.code}' does not allow decimal quantities.")

    if source_batch.quantity < qty:
        raise InventoryServiceError(
            f"Insufficient stock for transfer. Requested: {qty}, Available: {source_batch.quantity}"
        )

    from_bin_id = source_batch.bin_id
    source_batch.quantity -= qty

    # Find or create target batch matching same item, target bin, batch_code, and expiration_date
    stmt = db.select(InventoryBatch).filter_by(
        item_id=source_batch.item_id,
        bin_id=target_bin_id,
    )
    if source_batch.batch_code:
        stmt = stmt.filter_by(batch_code=source_batch.batch_code)
    else:
        stmt = stmt.filter(InventoryBatch.batch_code.is_(None))

    if source_batch.expiration_date:
        stmt = stmt.filter_by(expiration_date=source_batch.expiration_date)
    else:
        stmt = stmt.filter(InventoryBatch.expiration_date.is_(None))

    target_batch = db.session.scalar(stmt)

    if target_batch:
        target_batch.quantity += qty
    else:
        target_batch = InventoryBatch(
            item_id=source_batch.item_id,
            bin_id=target_bin_id,
            batch_code=source_batch.batch_code,
            expiration_date=source_batch.expiration_date,
            quantity=qty,
            unit_cost=source_batch.unit_cost,
            received_at=datetime.now(timezone.utc),
        )
        db.session.add(target_batch)

    db.session.flush()

    tx = InventoryTransaction(
        item_id=source_batch.item_id,
        batch_id=target_batch.id,
        from_bin_id=from_bin_id,
        to_bin_id=target_bin_id,
        user_id=_get_current_user_id(),
        movement_type="TRANSFER",
        quantity=qty,
        note=note,
    )
    db.session.add(tx)

    remaining_source = source_batch
    if source_batch.quantity == 0:
        db.session.delete(source_batch)
        remaining_source = None

    db.session.commit()
    return remaining_source, target_batch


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

    delta = new_qty - batch.quantity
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
        .filter(InventoryItem.is_active.is_(True),
        InventoryItem.is_stocked.is_(True),
        InventoryItem.min_quantity > 0)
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
    """Update a batch's expiration date / LOT / unit cost, auto-merging if an identical batch exists in the same bin."""
    batch = db.session.get(InventoryBatch, batch_id)
    if not batch:
        raise InventoryServiceError("Stock batch not found.")

    clean_code = batch_code.strip()[:64] if batch_code and batch_code.strip() else None
    clean_cost = (
        Decimal(str(unit_cost))
        if unit_cost is not None and str(unit_cost).strip() != ""
        else batch.unit_cost
    )

    # Check if another batch in the same bin has the exact same (item_id, batch_code, expiration_date)
    stmt = db.select(InventoryBatch).filter(
        InventoryBatch.item_id == batch.item_id,
        InventoryBatch.bin_id == batch.bin_id,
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
    """Split `split_quantity` off an existing batch into a separate batch (e.g. with a different expiration date)."""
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

    # Find or create matching target batch in the same bin
    stmt = db.select(InventoryBatch).filter(
        InventoryBatch.item_id == source.item_id,
        InventoryBatch.bin_id == source.bin_id,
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
# BIN STOCKTAKE (PHYSICAL INVENTORY COUNT & RECONCILIATION — v8.6.0)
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
    """Return {(item_id, expiration_date): total_book_quantity} currently stored in `bin_id` (v9.6.0)."""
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
) -> InventoryStocktakeLine:
    """Record or update a counted (item, expiration_date) pair inside an OPEN stocktake session (v9.6.0)."""
    stocktake = db.session.get(InventoryStocktake, stocktake_id)
    if not stocktake or stocktake.status != "OPEN":
        raise InventoryServiceError("Open stocktake session not found.")

    item = db.session.get(InventoryItem, item_id)
    if not item or not item.is_active:
        raise InventoryServiceError("Catalog item not found or inactive.")

    if not item.is_stocked:
        item.is_stocked = True

    qty = Decimal(str(counted_quantity))
    if qty < 0:
        raise InventoryServiceError("Counted quantity cannot be negative.")

    if not item.unit.allow_decimals and qty % 1 != 0:
        raise InventoryServiceError(f"Unit '{item.unit.code}' does not allow decimal quantities.")

    stmt = db.select(InventoryStocktakeLine).filter_by(
        stocktake_id=stocktake.id,
        item_id=item.id,
    )
    if expiration_date:
        stmt = stmt.filter_by(expiration_date=expiration_date)
    else:
        stmt = stmt.filter(InventoryStocktakeLine.expiration_date.is_(None))

    line = db.session.scalar(stmt)
    clean_note = (note or "").strip()[:255] or None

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
    """Finalize an OPEN stocktake and reconcile each (item_id, expiration_date) pair in the bin (v9.6.0)."""
    stocktake = db.session.get(InventoryStocktake, stocktake_id)
    if not stocktake or stocktake.status != "OPEN":
        raise InventoryServiceError("Open stocktake session not found.")

    bin_id = stocktake.bin_id
    book_map = get_bin_book_batches(bin_id)
    counted_map: dict[tuple[int, date | None], Decimal] = {
        (line.item_id, line.expiration_date): Decimal(str(line.counted_quantity))
        for line in stocktake.lines
    }

    all_keys = sorted(
        set(book_map.keys()) | set(counted_map.keys()),
        key=lambda k: (k[0], k[1] or date.max),
    )
    plus_tx_count = 0
    minus_tx_count = 0
    user_id = _get_current_user_id()

    for item_id, exp_date in all_keys:
        book_qty = book_map.get((item_id, exp_date), Decimal("0.00"))
        counted_qty = counted_map.get((item_id, exp_date), Decimal("0.00"))
        delta = counted_qty - book_qty
        exp_label = f" [exp: {exp_date.isoformat()}]" if exp_date else ""

        if delta == 0:
            continue

        b_stmt = db.select(InventoryBatch).filter_by(item_id=item_id, bin_id=bin_id)
        if exp_date:
            b_stmt = b_stmt.filter_by(expiration_date=exp_date)
        else:
            b_stmt = b_stmt.filter(InventoryBatch.expiration_date.is_(None))

        if delta > 0:
            target_batch = db.session.scalar(b_stmt.order_by(InventoryBatch.id.desc()))
            if target_batch:
                target_batch.quantity = Decimal(str(target_batch.quantity)) + delta
            else:
                target_batch = InventoryBatch(
                    item_id=item_id,
                    bin_id=bin_id,
                    batch_code=f"ST-{stocktake.id}",
                    expiration_date=exp_date,
                    quantity=delta,
                    received_at=datetime.now(timezone.utc),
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
                note=f"Stocktake #{stocktake.id}{exp_label} (+) surplus (book {book_qty} -> counted {counted_qty})",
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
                batch_id=last_batch_id if db.session.get(InventoryBatch, last_batch_id) else None,
                from_bin_id=bin_id,
                to_bin_id=None,
                user_id=user_id,
                movement_type="ADJUST",
                quantity=abs(delta),
                note=f"Stocktake #{stocktake.id}{exp_label} (-) shortage (book {book_qty} -> counted {counted_qty})",
            )
            db.session.add(tx_minus)
            minus_tx_count += 1

    stocktake.status = "COMPLETED"
    stocktake.completed_at = datetime.now(timezone.utc)
    db.session.commit()
    return {"plus_transactions": plus_tx_count, "minus_transactions": minus_tx_count}
