"""Integration tests for v8.6.0 Inventory Bin Stocktake (physical count & +/- stock reconciliation)."""
from decimal import Decimal
from app.cli import ensure_currencies_and_countries, ensure_default_apps, ensure_default_units
from app.extensions import db
from app.models.inventory import (
    InventoryBin,
    InventoryItem,
    InventoryLocation,
    InventoryStocktake,
    InventoryTransaction,
    InventoryUnit,
)
from app.models.user import User
from app.services.inventory_service import get_bin_book_quantities, receive_stock


def test_v860_bin_stocktake_reconciles_surplus_shortage_and_missing_items(client, app):
    """Verify full bin stocktake lifecycle: start session, record found items, and reconcile with + and - transactions."""
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="v860_admin", display_name="v8.6 Admin", is_admin=True)
    admin.set_password("pass123")

    loc = InventoryLocation(code="PANTRY", name="Main Pantry")
    bin_a = InventoryBin(location=loc, name="Shelf A")
    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))

    tomatoes = InventoryItem(name="Canned Tomatoes", unit_id=unit_pcs.id, is_stocked=True, is_active=True)
    pasta = InventoryItem(name="Durum Pasta", unit_id=unit_pcs.id, is_stocked=True, is_active=True)
    flour = InventoryItem(name="Wheat Flour", unit_id=unit_pcs.id, is_stocked=True, is_active=True)
    olive_oil = InventoryItem(name="Extra Virgin Olive Oil", unit_id=unit_pcs.id, is_stocked=True, is_active=True)

    db.session.add_all([admin, loc, bin_a, tomatoes, pasta, flour, olive_oil])
    db.session.commit()

    client.post("/login", data={"username": "v860_admin", "password": "pass123"})

    # Seed initial book stock in Shelf A:
    # - Canned Tomatoes: 10 pcs (we will count 7 -> shortage of -3)
    # - Durum Pasta: 2 pcs (we will count 5 -> surplus of +3)
    # - Wheat Flour: 4 pcs (not counted at all -> shortage of -4, reduced to 0)
    # - Olive Oil: 0 pcs in book (we will count 2 -> surplus of +2)
    receive_stock(item_id=tomatoes.id, bin_id=bin_a.id, quantity=Decimal("10"))
    receive_stock(item_id=pasta.id, bin_id=bin_a.id, quantity=Decimal("2"))
    receive_stock(item_id=flour.id, bin_id=bin_a.id, quantity=Decimal("4"))

    # 1. Start Stocktake session for Shelf A
    start_resp = client.post(
        "/inventory/stocktake/start",
        data={"bin_id": str(bin_a.id), "note": "Q4 Pantry Audit"},
        follow_redirects=True,
    )
    assert start_resp.status_code == 200
    st = db.session.scalar(db.select(InventoryStocktake).filter_by(bin_id=bin_a.id, status="OPEN"))
    assert st is not None

    # 2. Record found items on the worksheet
    client.post(
        f"/inventory/stocktake/{st.id}/line",
        data={"item_id": str(tomatoes.id), "counted_quantity": "7", "mode": "set"},
        follow_redirects=True,
    )
    client.post(
        f"/inventory/stocktake/{st.id}/line",
        data={"item_id": str(pasta.id), "counted_quantity": "3", "mode": "set"},
        follow_redirects=True,
    )
    # Test 'add' mode (found 2 more packs of pasta in the back of the shelf -> 3 + 2 = 5)
    client.post(
        f"/inventory/stocktake/{st.id}/line",
        data={"item_id": str(pasta.id), "counted_quantity": "2", "mode": "add"},
        follow_redirects=True,
    )
    client.post(
        f"/inventory/stocktake/{st.id}/line",
        data={"item_id": str(olive_oil.id), "counted_quantity": "2", "mode": "set"},
        follow_redirects=True,
    )

    # 3. Complete Stocktake & reconcile bin stock
    comp_resp = client.post(f"/inventory/stocktake/{st.id}/complete", follow_redirects=True)
    assert comp_resp.status_code == 200
    db.session.refresh(st)
    assert st.status == "COMPLETED"

    # 4. Verify final bin stock matches physical count exactly
    final_book = get_bin_book_quantities(bin_a.id)
    assert final_book.get(tomatoes.id) == Decimal("7.00")
    assert final_book.get(pasta.id) == Decimal("5.00")
    assert final_book.get(olive_oil.id) == Decimal("2.00")
    assert flour.id not in final_book  # Reduced to 0 and batch removed

    # 5. Verify +/- ADJUST transactions were created with Stocktake reference
    adjust_txns = db.session.scalars(
        db.select(InventoryTransaction).filter_by(movement_type="ADJUST")
    ).all()
    assert len(adjust_txns) == 4  # 2 surplus (+) and 2 shortage (-)

    plus_txns = [t for t in adjust_txns if t.to_bin_id == bin_a.id and t.from_bin_id is None]
    minus_txns = [t for t in adjust_txns if t.from_bin_id == bin_a.id and t.to_bin_id is None]
    assert len(plus_txns) == 2
    assert len(minus_txns) == 2
