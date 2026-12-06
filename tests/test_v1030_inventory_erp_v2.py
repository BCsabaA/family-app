"""Integration tests for v10.3.0 Inventory ERP v2: Multi-UoM, Multi-Barcode lookup, Opened status & move modal, Stocktake integration, Backup catalog, and EN/HU i18n."""
from datetime import date
from decimal import Decimal
import io
import zipfile
from app.cli import ensure_currencies_and_countries, ensure_default_apps, ensure_default_units
from app.extensions import db
from app.models.inventory import (
    InventoryBatch,
    InventoryBin,
    InventoryItem,
    InventoryItemBarcode,
    InventoryItemUnit,
    InventoryLocation,
    InventoryStocktake,
    InventoryTransaction,
    InventoryUnit,
)
from app.models.user import User


def test_v1030_multi_units_multi_barcodes_lookup_receive_and_open_move(client, app):
    """Verify multi-unit multipliers, unit-linked manufacturer barcodes, barcode lookup API, multi-unit receipt, pack breakdown, and opening with bin move + shorter expiry."""
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="v1030_inv", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)

    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))
    unit_pack = db.session.scalar(db.select(InventoryUnit).filter_by(code="pack"))
    if not unit_pack:
        unit_pack = InventoryUnit(code="pack", name="Pack", allow_decimals=False)
        db.session.add(unit_pack)

    loc = InventoryLocation(code="KIT", name="Kitchen")
    db.session.add(loc)
    db.session.flush()
    bin_pantry = InventoryBin(location_id=loc.id, name="Pantry")
    bin_fridge = InventoryBin(location_id=loc.id, name="Fridge")
    db.session.add_all([bin_pantry, bin_fridge])
    db.session.flush()

    water = InventoryItem(
        name="Sparkling Water 1.5L",
        unit_id=unit_pcs.id,
        default_bin_id=bin_pantry.id,
        is_stocked=True,
        track_expiration=True,
    )
    db.session.add(water)
    db.session.commit()

    client.post("/login", data={"username": "v1030_inv", "password": "pass123"})

    # 1. Configure alternative unit: 1 pack = 6 pcs
    r_unit = client.post(
        f"/inventory/items/{water.id}/units/save",
        data={
            "unit_id": str(unit_pack.id),
            "conversion_factor": "6",
            "is_default_receive": "1",
            "is_default_display": "1",
        },
        follow_redirects=True,
    )
    assert r_unit.status_code == 200
    au = db.session.scalar(db.select(InventoryItemUnit).filter_by(item_id=water.id, unit_id=unit_pack.id))
    assert au is not None and au.conversion_factor == Decimal("6.0000")

    # 2. Add two manufacturer barcodes: bottle barcode (pcs) and 6-pack barcode (pack)
    client.post(
        f"/inventory/items/{water.id}/barcodes/add",
        data={"barcode": "5991111111111", "unit_id": str(unit_pcs.id), "label": "Brand A bottle", "is_primary": "1"},
        follow_redirects=True,
    )
    client.post(
        f"/inventory/items/{water.id}/barcodes/add",
        data={"barcode": "5992222222222", "unit_id": str(unit_pack.id), "label": "Brand B 6-pack"},
        follow_redirects=True,
    )
    assert len(db.session.scalars(db.select(InventoryItemBarcode).filter_by(item_id=water.id)).all()) == 2

    # 3. Barcode lookup API resolves 6-pack barcode directly to pack unit (factor=6)
    lk = client.get("/inventory/api/barcode-lookup?code=5992222222222")
    assert lk.status_code == 200
    lk_data = lk.get_json()
    assert lk_data["item_id"] == water.id
    assert lk_data["unit_id"] == unit_pack.id
    assert lk_data["factor"] == 6.0

    # 4. Receive 2 packs into Pantry -> stored as 12 pcs in base unit
    rec = client.post(
        "/inventory/stock/receive",
        data={
            "item_id": str(water.id),
            "bin_id": str(bin_pantry.id),
            "unit_id": str(unit_pack.id),
            "quantity": "2",
            "expiration_date": "2027-06-01",
        },
        follow_redirects=True,
    )
    assert rec.status_code == 200
    sealed_batch = db.session.scalar(db.select(InventoryBatch).filter_by(item_id=water.id, is_opened=False))
    assert sealed_batch is not None
    assert sealed_batch.quantity == Decimal("12.00")

    # Stock dashboard shows barcode filter match and pack breakdown
    stock_html = client.get("/inventory/stock?q=5992222222222").data.decode("utf-8")
    assert "Sparkling Water 1.5L" in stock_html
    assert "2 pack" in stock_html

    # 5. Open 1 bottle, move it to Fridge, and set shorter expiry date
    op = client.post(
        "/inventory/stock/open",
        data={
            "batch_id": str(sealed_batch.id),
            "quantity": "1",
            "unit_id": str(unit_pcs.id),
            "target_bin_id": str(bin_fridge.id),
            "new_expiration_date": "2026-12-10",
            "note": "Chilled for dinner",
        },
        follow_redirects=True,
    )
    assert op.status_code == 200
    db.session.expire_all()

    sealed_after = db.session.scalar(db.select(InventoryBatch).filter_by(item_id=water.id, is_opened=False))
    opened_after = db.session.scalar(db.select(InventoryBatch).filter_by(item_id=water.id, is_opened=True))
    assert sealed_after.quantity == Decimal("11.00")
    assert sealed_after.bin_id == bin_pantry.id
    assert opened_after is not None
    assert opened_after.quantity == Decimal("1.00")
    assert opened_after.bin_id == bin_fridge.id
    assert opened_after.expiration_date == date(2026, 12, 10)
    assert opened_after.opened_at is not None

    open_tx = db.session.scalar(db.select(InventoryTransaction).filter_by(movement_type="OPEN"))
    assert open_tx is not None and open_tx.quantity == Decimal("1.00")

    # 6. Backup export includes inv_item_units and inv_item_barcodes
    bk = client.post(
        "/admin/backups/export",
        data={"tables": ["inv_units", "inv_items", "inv_item_units", "inv_item_barcodes"]},
    )
    assert bk.status_code == 200
    with zipfile.ZipFile(io.BytesIO(bk.data), "r") as zf:
        names = zf.namelist()
        assert any(n.endswith("_inv_item_units.csv") for n in names)
        assert any(n.endswith("_inv_item_barcodes.csv") for n in names)


def test_v1030_stocktake_reconciles_opened_state_and_alternative_units_with_hu_i18n(client, app):
    """Verify Bin Stocktake counts items using alternative units and separates Sealed vs Opened stock on reconciliation."""
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="v1030_st", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)

    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))
    unit_pack = db.session.scalar(db.select(InventoryUnit).filter_by(code="pack"))
    if not unit_pack:
        unit_pack = InventoryUnit(code="pack", name="Pack", allow_decimals=False)
        db.session.add(unit_pack)

    loc = InventoryLocation(code="PAN", name="Pantry")
    db.session.add(loc)
    db.session.flush()
    shelf = InventoryBin(location_id=loc.id, name="Shelf 1")
    db.session.add(shelf)
    db.session.flush()

    milk = InventoryItem(name="Milk 1L", unit_id=unit_pcs.id, default_bin_id=shelf.id, is_stocked=True)
    db.session.add(milk)
    db.session.flush()
    db.session.add(InventoryItemUnit(item_id=milk.id, unit_id=unit_pack.id, conversion_factor=Decimal("6")))
    db.session.commit()

    client.post("/login", data={"username": "v1030_st", "password": "pass123"})

    # Start stocktake
    client.post("/inventory/stocktake/start", data={"bin_id": str(shelf.id)}, follow_redirects=True)
    st = db.session.scalar(db.select(InventoryStocktake).filter_by(bin_id=shelf.id, status="OPEN"))
    assert st is not None

    # Record 2 sealed packs (= 12 pcs) + 1 opened pc
    client.post(
        f"/inventory/stocktake/{st.id}/line",
        data={
            "item_id": str(milk.id),
            "counted_quantity": "2",
            "unit_id": str(unit_pack.id),
            "is_opened": "0",
            "mode": "set",
        },
        follow_redirects=True,
    )
    client.post(
        f"/inventory/stocktake/{st.id}/line",
        data={
            "item_id": str(milk.id),
            "counted_quantity": "1",
            "unit_id": str(unit_pcs.id),
            "is_opened": "1",
            "mode": "set",
        },
        follow_redirects=True,
    )

    # Complete & reconcile
    done = client.post(f"/inventory/stocktake/{st.id}/complete", follow_redirects=True)
    assert done.status_code == 200

    sealed_b = db.session.scalar(db.select(InventoryBatch).filter_by(item_id=milk.id, bin_id=shelf.id, is_opened=False))
    opened_b = db.session.scalar(db.select(InventoryBatch).filter_by(item_id=milk.id, bin_id=shelf.id, is_opened=True))
    assert sealed_b is not None and sealed_b.quantity == Decimal("12.00")
    assert opened_b is not None and opened_b.quantity == Decimal("1.00")

    # Verify Hungarian localization on packaging and stock pages
    client.post("/settings", data={"language": "hu"}, follow_redirects=True)
    pkg_hu = client.get(f"/inventory/items/{milk.id}/packaging").data.decode("utf-8")
    assert "Alternatív mértékegységek és szorzók" in pkg_hu
    assert "Termék vonalkódok" in pkg_hu
    stock_hu = client.get("/inventory/stock").data.decode("utf-8")
    assert "Bontott" in stock_hu
    assert "Bontatlan" in stock_hu
