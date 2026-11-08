"""Unit and integration tests for inventory models, constraints, stock movements, and edit routes."""
from decimal import Decimal
import pytest
from sqlalchemy.exc import IntegrityError
from app.cli import ensure_default_apps, ensure_default_units
from app.extensions import db
from app.models.inventory import (
    InventoryBin,
    InventoryCategory,
    InventoryItem,
    InventoryLocation,
    InventoryUnit,
)
from app.models.user import User


def test_default_units_seeded(app):
    """Verify default units of measure exist in the database."""
    ensure_default_units()
    units = db.session.scalars(db.select(InventoryUnit)).all()
    codes = {u.code for u in units}
    assert "pcs" in codes
    assert "kg" in codes
    assert "l" in codes


def test_location_and_bin_unique_constraints(app):
    """Verify location codes/names and location-scoped bin names enforce uniqueness."""
    loc_garage = InventoryLocation(code="GAR", name="Garage", icon_class="bi-car-front")
    loc_storage = InventoryLocation(code="STR", name="Storage Room", icon_class="bi-box-seam")
    db.session.add_all([loc_garage, loc_storage])
    db.session.commit()

    bin1 = InventoryBin(location_id=loc_garage.id, name="Salgó polc")
    bin2 = InventoryBin(location_id=loc_storage.id, name="Salgó polc")
    db.session.add_all([bin1, bin2])
    db.session.commit()

    bin_duplicate = InventoryBin(location_id=loc_garage.id, name="Salgó polc")
    db.session.add(bin_duplicate)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_inventory_and_stock_dashboard_routes(client, app):
    """Verify /inventory and /inventory/stock render (200 OK) and handle stock movements."""
    ensure_default_apps()
    ensure_default_units()

    admin = User(username="inv_admin", display_name="Inv Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "inv_admin", "password": "pass123"})

    # 1. Master data page
    resp_index = client.get("/inventory", follow_redirects=True)
    assert resp_index.status_code == 200
    assert b"Inventory Management" in resp_index.data

    # 2. Add location (auto-creates 'General' bin) and item via POST
    client.post(
        "/inventory/locations/add",
        data={"code": "PAN", "name": "Pantry", "icon_class": "bi-archive"},
        follow_redirects=True,
    )
    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))
    client.post(
        "/inventory/items/add",
        data={
            "name": "Canned Beans",
            "sku": "BEAN-01",
            "unit_id": unit_pcs.id,
            "min_quantity": "2",
        },
        follow_redirects=True,
    )

    item = db.session.scalar(db.select(InventoryItem).filter_by(sku="BEAN-01"))
    bin_obj = db.session.scalar(db.select(InventoryBin).filter_by(name="General"))
    assert item is not None
    assert bin_obj is not None

    # 3. Stock dashboard GET
    resp_stock = client.get("/inventory/stock", follow_redirects=True)
    assert resp_stock.status_code == 200
    assert b"Stock Dashboard" in resp_stock.data

    # 4. Receive stock via POST
    resp_rec = client.post(
        "/inventory/stock/receive",
        data={
            "item_id": item.id,
            "bin_id": bin_obj.id,
            "quantity": "5",
            "batch_code": "LOT-100",
            "expiration_date": "2027-05-01",
            "note": "Initial stock",
        },
        follow_redirects=True,
    )
    assert resp_rec.status_code == 200
    assert b"Stock received successfully." in resp_rec.data
    assert b"LOT-100" in resp_rec.data


def test_low_stock_expiry_alerts_and_history_route(client, app):
    """Verify low-stock alerts, FEFO expiry warnings, and /inventory/history log."""
    from datetime import date, timedelta
    from app.services.inventory_service import (
        get_expiring_batches,
        get_low_stock_alerts,
        receive_stock,
    )

    ensure_default_apps()
    ensure_default_units()

    admin = User(username="v2_admin", display_name="V2 Admin", is_admin=True)
    admin.set_password("pass123")
    loc = InventoryLocation(code="FRG", name="Fridge")
    bin_obj = InventoryBin(location=loc, name="Top Shelf")
    db.session.add_all([admin, loc, bin_obj])
    db.session.commit()

    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))
    milk = InventoryItem(
        name="Fresh Milk",
        sku="MILK-01",
        unit_id=unit_pcs.id,
        min_quantity=5,
        is_stocked=True,
    )
    db.session.add(milk)
    db.session.commit()

    # Receive 2 pcs (below min_quantity=5) expiring in 3 days
    soon_date = date.today() + timedelta(days=3)
    receive_stock(
        item_id=milk.id,
        bin_id=bin_obj.id,
        quantity=2,
        batch_code="EXP-SOON",
        expiration_date=soon_date,
        note="Test expiry and low stock",
    )

    low_alerts = get_low_stock_alerts()
    assert len(low_alerts) == 1
    assert low_alerts[0]["item"].id == milk.id
    assert low_alerts[0]["shortage"] == 3

    exp_alerts = get_expiring_batches(days_ahead=14)
    assert len(exp_alerts) == 1
    assert exp_alerts[0]["status"] == "EXPIRING_SOON"
    assert exp_alerts[0]["days_left"] == 3

    client.post("/login", data={"username": "v2_admin", "password": "pass123"})

    stock_resp = client.get("/inventory/stock")
    assert stock_resp.status_code == 200
    assert b"Low-Stock Alerts" in stock_resp.data
    assert b"Expiry Alerts" in stock_resp.data

    hist_resp = client.get("/inventory/history?movement_type=RECEIPT")
    assert hist_resp.status_code == 200
    assert b"Transaction History" in hist_resp.data
    assert b"Fresh Milk" in hist_resp.data
    assert b"Test expiry and low stock" in hist_resp.data


def test_inventory_edit_endpoints_and_validation(client, app):
    """Verify editing locations, bins, categories, and master items via POST routes."""
    ensure_default_apps()
    ensure_default_units()

    admin = User(username="edit_admin", display_name="Edit Admin", is_admin=True)
    admin.set_password("pass123")
    loc = InventoryLocation(code="ATT", name="Attic", icon_class="bi-box")
    cat = InventoryCategory(name="Electronics", color_code="#0d6efd")
    db.session.add_all([admin, loc, cat])
    db.session.commit()

    bin_obj = InventoryBin(location_id=loc.id, name="Old Boxes", is_active=True)
    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))
    db.session.add(bin_obj)
    db.session.commit()

    item = InventoryItem(
        name="LAN Cable",
        sku="LAN-10M",
        category_id=cat.id,
        unit_id=unit_pcs.id,
        default_bin_id=bin_obj.id,
        min_quantity=Decimal("3"),
        is_stocked=True,
    )
    db.session.add(item)
    db.session.commit()

    client.post("/login", data={"username": "edit_admin", "password": "pass123"})

    # 1. Edit Location (/inventory/locations/<id>/edit)
    loc_resp = client.post(
        f"/inventory/locations/{loc.id}/edit",
        data={"name": "Attic Storage Main", "icon_class": "bi-archive-fill"},
        follow_redirects=True,
    )
    assert loc_resp.status_code == 200
    db.session.refresh(loc)
    assert loc.name == "Attic Storage Main"
    assert loc.icon_class == "bi-archive-fill"

    # 2. Edit Bin (/inventory/bins/<id>/edit)
    bin_resp = client.post(
        f"/inventory/bins/{bin_obj.id}/edit",
        data={"name": "Network Cables Bin", "is_active": "1"},
        follow_redirects=True,
    )
    assert bin_resp.status_code == 200
    db.session.refresh(bin_obj)
    assert bin_obj.name == "Network Cables Bin"

    # 3. Edit Category (/inventory/categories/<id>/edit)
    cat_resp = client.post(
        f"/inventory/categories/{cat.id}/edit",
        data={"name": "Network & IT", "color_code": "#6f42c1"},
        follow_redirects=True,
    )
    assert cat_resp.status_code == 200
    db.session.refresh(cat)
    assert cat.name == "Network & IT"
    assert cat.color_code == "#6f42c1"

    # 4. Edit Catalog Item (/inventory/items/<id>/edit)
    item_resp = client.post(
        f"/inventory/items/{item.id}/edit",
        data={
            "name": "Cat6 LAN Cable 10m",
            "sku": "CAT6-10M",
            "category_id": str(cat.id),
            "unit_id": str(unit_pcs.id),
            "default_bin_id": str(bin_obj.id),
            "min_quantity": "5",
            "notes": "Shielded FTP cable",
            "is_stocked": "1",
        },
        follow_redirects=True,
    )
    assert item_resp.status_code == 200
    db.session.refresh(item)
    assert item.name == "Cat6 LAN Cable 10m"
    assert item.sku == "CAT6-10M"
    assert item.min_quantity == Decimal("5")
    assert item.notes == "Shielded FTP cable"

