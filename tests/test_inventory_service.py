"""Unit tests for v1.2.0 inventory service layer movements."""
from decimal import Decimal
import pytest
from app.extensions import db
from app.models.inventory import InventoryBatch, InventoryBin, InventoryItem, InventoryLocation, InventoryTransaction, InventoryUnit
from app.services.inventory_service import InventoryServiceError, adjust_stock, issue_stock, receive_stock, transfer_stock


@pytest.fixture
def inventory_setup(app):
    """Seed test location, bin, unit, and item."""
    loc = InventoryLocation(code="GAR", name="Garage")
    bin_obj = InventoryBin(location=loc, name="Shelf 1")
    unit_pcs = InventoryUnit(code="pcs", name="Pieces", allow_decimals=False)
    unit_kg = InventoryUnit(code="kg", name="Kilograms", allow_decimals=True)
    item = InventoryItem(name="Test Screwdriver", unit=unit_pcs)
    item_sugar = InventoryItem(name="Brown Sugar", unit=unit_kg)

    db.session.add_all([loc, bin_obj, unit_pcs, unit_kg, item, item_sugar])
    db.session.commit()
    return {"loc": loc, "bin": bin_obj, "unit_pcs": unit_pcs, "unit_kg": unit_kg, "item": item, "item_sugar": item_sugar}


def test_receive_stock_creates_and_merges_batches(inventory_setup):
    """Verify RECEIPT adds new batches or merges matching existing ones."""
    item = inventory_setup["item"]
    bin_obj = inventory_setup["bin"]

    # 1. Receive initial batch
    batch1 = receive_stock(item_id=item.id, bin_id=bin_obj.id, quantity=10, note="Initial buy")
    assert batch1.quantity == Decimal("10")
    assert db.session.scalar(db.select(db.func.count(InventoryBatch.id))) == 1

    # 2. Receive matching batch (same bin, no batch_code, no expiration) -> should merge
    batch2 = receive_stock(item_id=item.id, bin_id=bin_obj.id, quantity=5)
    assert batch2.id == batch1.id
    assert batch2.quantity == Decimal("15")
    assert db.session.scalar(db.select(db.func.count(InventoryBatch.id))) == 1

    # Verify transaction log
    txs = db.session.scalars(db.select(InventoryTransaction)).all()
    assert len(txs) == 2
    assert txs[0].movement_type == "RECEIPT"
    assert txs[0].quantity == Decimal("10")


def test_decimal_validation_on_units(inventory_setup):
    """Verify units with allow_decimals=False reject fractional quantities."""
    item_pcs = inventory_setup["item"]
    item_kg = inventory_setup["item_sugar"]
    bin_obj = inventory_setup["bin"]

    # Decimal on 'pcs' item should raise error
    with pytest.raises(InventoryServiceError, match="does not allow decimal"):
        receive_stock(item_id=item_pcs.id, bin_id=bin_obj.id, quantity=2.5)

    # Decimal on 'kg' item should succeed
    batch = receive_stock(item_id=item_kg.id, bin_id=bin_obj.id, quantity=2.5)
    assert batch.quantity == Decimal("2.5")


def test_issue_and_scrap_stock(inventory_setup):
    """Verify ISSUE and SCRAP reduce quantity and delete batch when 0."""
    item = inventory_setup["item"]
    bin_obj = inventory_setup["bin"]

    batch = receive_stock(item_id=item.id, bin_id=bin_obj.id, quantity=10)

    # Issue 4 items
    remaining = issue_stock(batch_id=batch.id, quantity=4, movement_type="ISSUE")
    assert remaining.quantity == Decimal("6")

    # Issue remaining 6 items -> batch should be deleted
    deleted_result = issue_stock(batch_id=batch.id, quantity=6, movement_type="SCRAP")
    assert deleted_result is None
    assert db.session.get(InventoryBatch, batch.id) is None


def test_transfer_stock_between_bins(inventory_setup):
    """Verify TRANSFER moves stock from source batch to target bin batch."""
    item = inventory_setup["item"]
    loc = inventory_setup["loc"]
    bin1 = inventory_setup["bin"]

    bin2 = InventoryBin(location=loc, name="Shelf 2")
    db.session.add(bin2)
    db.session.commit()

    batch1 = receive_stock(item_id=item.id, bin_id=bin1.id, quantity=10)

    # Transfer 4 items from bin1 to bin2
    src, target = transfer_stock(batch_id=batch1.id, target_bin_id=bin2.id, quantity=4, note="Relocate")
    assert src.quantity == Decimal("6")
    assert target.quantity == Decimal("4")
    assert target.bin_id == bin2.id


def test_adjust_stock_quantities(inventory_setup):
    """Verify ADJUST sets exact inventory count."""
    item = inventory_setup["item"]
    bin_obj = inventory_setup["bin"]

    batch = receive_stock(item_id=item.id, bin_id=bin_obj.id, quantity=10)

    # Adjust down to 7
    adjusted = adjust_stock(batch_id=batch.id, new_quantity=7, note="Count recount")
    assert adjusted.quantity == Decimal("7")

    # Adjust to 0 -> should delete batch
    zero_result = adjust_stock(batch_id=batch.id, new_quantity=0, note="Write-off")
    assert zero_result is None
