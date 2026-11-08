"""Inventory business logic and stock movement service layer."""
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal
from flask_login import current_user
from sqlalchemy.exc import IntegrityError
from app.extensions import db
from app.models.inventory import InventoryBatch, InventoryBin, InventoryItem, InventoryTransaction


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


def get_expiring_batches(days_ahead: int = 14) -> list[dict]:
    """Return active batches that are already expired or expiring within `days_ahead` days (FEFO)."""
    today = date.today()
    cutoff = today + timedelta(days=days_ahead)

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
