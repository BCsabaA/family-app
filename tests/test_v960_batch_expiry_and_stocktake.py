"""Integration tests for v9.6.0: track_expiration flag, admin expiry_alert_days, batch edit/split, multi-expiry receive & stocktake, and Inbox expiry workflows."""
from datetime import date, timedelta
from decimal import Decimal
from app.cli import ensure_currencies_and_countries, ensure_default_apps, ensure_default_units
from app.extensions import db
from app.models.inventory import (
    InventoryBatch,
    InventoryBin,
    InventoryItem,
    InventoryLocation,
    InventoryStocktake,
    InventoryUnit,
)
from app.models.user import User
from app.services.inventory_service import get_expiry_alert_days, receive_stock


def test_v960_track_expiration_batch_split_stocktake_and_inbox_workflows(client, app):
    """Verify full v9.6.0 expiration lifecycle across Admin settings, Catalog, Stock Dashboard, Bin Stocktake, and Evening Review."""
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="v960_admin", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")

    loc = InventoryLocation(code="FRIDGE2", name="Kitchen Fridge")
    bin_main = InventoryBin(location=loc, name="Top Shelf")
    unit_l = db.session.scalar(db.select(InventoryUnit).filter_by(code="l"))
    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))

    milk = InventoryItem(
        name="Fresh Milk 2.8%",
        unit_id=unit_l.id,
        default_bin=bin_main,
        is_stocked=True,
        track_expiration=True,
        is_active=True,
    )
    screws = InventoryItem(
        name="Wood Screws 4x40",
        unit_id=unit_pcs.id,
        default_bin=bin_main,
        is_stocked=True,
        track_expiration=False,
        is_active=True,
    )
    db.session.add_all([admin, loc, bin_main, milk, screws])
    db.session.commit()

    client.post("/login", data={"username": "v960_admin", "password": "pass123"})

    # 1. Admin UI: Update global expiry_alert_days to 21
    admin_resp = client.post(
        "/admin/settings/inventory",
        data={"expiry_alert_days": "21"},
        follow_redirects=True,
    )
    assert admin_resp.status_code == 200
    assert get_expiry_alert_days() == 21

    # 2. Multi-row Receive Stock: Receive Milk with 2 different expiration dates in a single form submission
    exp_near = (date.today() + timedelta(days=5)).isoformat()
    exp_far = (date.today() + timedelta(days=18)).isoformat()
    rec_resp = client.post(
        "/inventory/stock/receive",
        data={
            "item_id": str(milk.id),
            "bin_id": str(bin_main.id),
            "quantity": ["2", "4"],
            "expiration_date": [exp_near, exp_far],
            "batch_code": ["LOT-A", "LOT-B"],
            "note": "Multi-expiry receipt",
        },
        follow_redirects=True,
    )
    assert rec_resp.status_code == 200
    milk_batches = db.session.scalars(
        db.select(InventoryBatch).filter_by(item_id=milk.id).order_by(InventoryBatch.expiration_date.asc())
    ).all()
    assert len(milk_batches) == 2
    assert milk_batches[0].quantity == Decimal("2.00")
    assert milk_batches[1].quantity == Decimal("4.00")

    # 3. Split Batch on Stock Dashboard: split 1.5 l off the second batch into a 3rd expiration date
    exp_third = (date.today() + timedelta(days=25)).isoformat()
    split_resp = client.post(
        "/inventory/stock/split-batch",
        data={
            "batch_id": str(milk_batches[1].id),
            "split_quantity": "1.5",
            "new_expiration_date": exp_third,
            "new_batch_code": "LOT-C",
        },
        follow_redirects=True,
    )
    assert split_resp.status_code == 200
    assert db.session.scalar(db.select(db.func.count(InventoryBatch.id)).filter_by(item_id=milk.id)) == 3

    # 4. Edit Batch: update batch_code & expiration_date
    third_batch = db.session.scalar(db.select(InventoryBatch).filter_by(batch_code="LOT-C"))
    edit_resp = client.post(
        "/inventory/stock/edit-batch",
        data={
            "batch_id": str(third_batch.id),
            "expiration_date": exp_third,
            "batch_code": "LOT-C-UPD",
        },
        follow_redirects=True,
    )
    assert edit_resp.status_code == 200
    db.session.refresh(third_batch)
    assert third_batch.batch_code == "LOT-C-UPD"

    # 5. Bin Stocktake with expiration dates: count Milk separately by expiration_date
    client.post("/inventory/stocktake/start", data={"bin_id": str(bin_main.id)}, follow_redirects=True)
    st = db.session.scalar(db.select(InventoryStocktake).filter_by(bin_id=bin_main.id, status="OPEN"))
    assert st is not None

    # Count 1 l for exp_near (book was 2 -> shortage -1), keep 2.5 l for exp_far, and 0 for exp_third (unlisted -> -1.5)
    client.post(
        f"/inventory/stocktake/{st.id}/line",
        data={"item_id": str(milk.id), "expiration_date": exp_near, "counted_quantity": "1", "mode": "set"},
        follow_redirects=True,
    )
    client.post(
        f"/inventory/stocktake/{st.id}/line",
        data={"item_id": str(milk.id), "expiration_date": exp_far, "counted_quantity": "2.5", "mode": "set"},
        follow_redirects=True,
    )
    client.post(f"/inventory/stocktake/{st.id}/complete", follow_redirects=True)

    reconciled_batches = db.session.scalars(
        db.select(InventoryBatch).filter_by(item_id=milk.id, bin_id=bin_main.id).order_by(InventoryBatch.expiration_date.asc())
    ).all()
    assert len(reconciled_batches) == 2
    assert reconciled_batches[0].expiration_date.isoformat() == exp_near
    assert reconciled_batches[0].quantity == Decimal("1.00")
    assert reconciled_batches[1].expiration_date.isoformat() == exp_far
    assert reconciled_batches[1].quantity == Decimal("2.50")

    # 6. Evening Review (/inbox): Missing expiration batch (for track_expiration=True) & Expired batch workflows
    # Receive 3 l of Milk with NO expiration date (like a quick checkout) + 1 expired batch
    none_batch = receive_stock(item_id=milk.id, bin_id=bin_main.id, quantity=Decimal("3"), expiration_date=None)
    past_date = date.today() - timedelta(days=3)
    expired_batch = receive_stock(item_id=milk.id, bin_id=bin_main.id, quantity=Decimal("1"), expiration_date=past_date)

    # Stock dashboard filter for missing_expiry & expired
    flt_miss = client.get("/inventory/stock?expiry_status=missing_expiry")
    assert flt_miss.status_code == 200
    assert b"Fresh Milk 2.8%" in flt_miss.data

    flt_exp = client.get("/inventory/stock?expiry_status=expired")
    assert flt_exp.status_code == 200
    assert b"Expired" in flt_exp.data

    # Verify both appear on /inbox
    inbox_resp = client.get("/inbox")
    assert inbox_resp.status_code == 200
    assert b"6. Stock Missing Expiration Date" in inbox_resp.data
    assert b"7. Expired Stock Batches" in inbox_resp.data

    # Split 1 l off none_batch with exp_near, leaving 2 l with no expiration date
    client.post(
        f"/inbox/batches/{none_batch.id}/split-expiry",
        data={"split_quantity": "1", "expiration_date": exp_near},
        follow_redirects=True,
    )
    db.session.refresh(none_batch)
    assert none_batch.quantity == Decimal("2.00")
    assert none_batch.expiration_date is None

    # Set exp_far on the remaining 2 l
    client.post(
        f"/inbox/batches/{none_batch.id}/set-expiry",
        data={"expiration_date": exp_far},
        follow_redirects=True,
    )
    db.session.refresh(none_batch)
    assert none_batch.expiration_date.isoformat() == exp_far

    # Verify auto-merge when another batch with matching batch_code (None) gets the same expiration_date
    extra_none_batch = receive_stock(item_id=milk.id, bin_id=bin_main.id, quantity=Decimal("1"), expiration_date=None)
    client.post(
        f"/inbox/batches/{extra_none_batch.id}/set-expiry",
        data={"expiration_date": exp_far},
        follow_redirects=True,
    )
    assert db.session.get(InventoryBatch, extra_none_batch.id) is None  # Merged into none_batch!
    db.session.refresh(none_batch)
    assert none_batch.quantity == Decimal("3.00")

    # Scrap the expired batch from /inbox
    client.post(f"/inbox/batches/{expired_batch.id}/scrap", follow_redirects=True)
    assert db.session.get(InventoryBatch, expired_batch.id) is None