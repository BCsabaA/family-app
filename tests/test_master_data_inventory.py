"""Integration tests for Inventory & Catalog Master Data pages (v7.2.0)."""
from datetime import date
from app.cli import ensure_default_apps
from app.extensions import db
from app.models.finance import FinanceCategory
from app.models.inventory import (
    InventoryBin,
    InventoryCategory,
    InventoryItem,
    InventoryLocation,
    InventoryUnit,
)
from app.models.user import User


def test_master_data_inventory_entities_crud_filters_and_deactivation(client, app):
    """Verify Units, Locations, Bins, Inventory Categories, and Catalog Items master data pages."""
    ensure_default_apps()
    admin = User(username="inv_md_admin", display_name="Inv MD Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "inv_md_admin", "password": "pass123"})
    today_str = date.today().isoformat()

    # 1. Units of Measure (/master-data/units)
    client.post(
        "/master-data/units/save",
        data={"code": "kg", "name": "Kilogram", "allow_decimals": "1"},
    )
    unit = db.session.scalar(db.select(InventoryUnit).filter_by(code="kg"))
    assert unit is not None
    assert unit.created_by_id == admin.id

    u_resp = client.get(
        f"/master-data/units?q=Kilo&allow_decimals=yes&status=active&created_by_id={admin.id}&created_from={today_str}"
    )
    assert u_resp.status_code == 200
    assert b"Kilogram" in u_resp.data

    # 2. Storage Locations (/master-data/locations)
    client.post(
        "/master-data/locations/save",
        data={"code": "GARAGE", "name": "Garage Workshop", "description": "Tools & car parts", "sort_order": "10"},
    )
    loc = db.session.scalar(db.select(InventoryLocation).filter_by(code="GARAGE"))
    assert loc is not None

    loc_resp = client.get(f"/master-data/locations?q=GARAGE&created_by_id={admin.id}")
    assert loc_resp.status_code == 200
    assert b"Garage Workshop" in loc_resp.data

    # 3. Storage Bins (/master-data/bins)
    client.post(
        "/master-data/bins/save",
        data={"location_id": str(loc.id), "name": "Rack A1", "description": "Top shelf", "sort_order": "5"},
    )
    bin_obj = db.session.scalar(db.select(InventoryBin).filter_by(name="Rack A1"))
    assert bin_obj is not None

    bin_resp = client.get(f"/master-data/bins?q=Rack&location_id={loc.id}&created_by_id={admin.id}")
    assert bin_resp.status_code == 200
    assert b"Rack A1" in bin_resp.data

    # 4. Inventory Categories (/master-data/inventory-categories) with Finance sync
    client.post(
        "/master-data/inventory-categories/save",
        data={"name": "Auto Maintenance", "color_code": "#fd7e14", "sort_order": "30", "sync_finance": "1"},
    )
    icat = db.session.scalar(db.select(InventoryCategory).filter_by(name="Auto Maintenance"))
    assert icat is not None
    fcat = db.session.scalar(db.select(FinanceCategory).filter_by(name="Auto Maintenance"))
    assert fcat is not None

    # 5. Catalog Items (/master-data/items)
    client.post(
        "/master-data/items/save",
        data={
            "name": "5W-30 Motor Oil",
            "sku": "OIL-5W30",
            "category_id": str(icat.id),
            "unit_id": str(unit.id),
            "default_bin_id": str(bin_obj.id),
            "min_quantity": "1.00",
            "notes": "VW 507.00 spec",
            "is_stocked": "1",
        },
    )
    item = db.session.scalar(db.select(InventoryItem).filter_by(sku="OIL-5W30"))
    assert item is not None
    assert item.created_by_id == admin.id

    item_resp = client.get(
        f"/master-data/items?q=5W-30&category_id={icat.id}&unit_id={unit.id}"
        f"&default_bin_id={bin_obj.id}&is_stocked=yes&status=active&created_by_id={admin.id}"
    )
    assert item_resp.status_code == 200
    assert b"5W-30 Motor Oil" in item_resp.data

    # 6. Toggle deactivation across all 5 entities
    client.post(f"/master-data/items/{item.id}/toggle")
    client.post(f"/master-data/inventory-categories/{icat.id}/toggle")
    client.post(f"/master-data/bins/{bin_obj.id}/toggle")
    client.post(f"/master-data/locations/{loc.id}/toggle")
    client.post(f"/master-data/units/{unit.id}/toggle")

    db.session.refresh(item)
    db.session.refresh(icat)
    db.session.refresh(bin_obj)
    db.session.refresh(loc)
    db.session.refresh(unit)

    assert item.is_active is False
    assert icat.is_active is False
    assert bin_obj.is_active is False
    assert loc.is_active is False
    assert unit.is_active is False
