"""Integration tests for v9.8.2: EN/HU localization across Home Inventory pages and flash messages."""
from decimal import Decimal
from app.cli import ensure_currencies_and_countries, ensure_default_apps, ensure_default_units
from app.extensions import db
from app.models.inventory import InventoryBin, InventoryItem, InventoryLocation, InventoryUnit
from app.models.user import User


def test_v982_inventory_pages_and_flashes_localized_en_and_hu(client, app):
    """Verify /inventory, /inventory/stock, /inventory/stocktake, /inventory/history render in EN by default and switch cleanly to HU."""
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="v982_admin", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    loc = InventoryLocation(code="KAMRA82", name="Kamra")
    bin_obj = InventoryBin(location=loc, name="Polc A")
    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))
    db.session.add_all([admin, loc, bin_obj])
    db.session.flush()

    item = InventoryItem(
        name="Paradicsomkonzerv",
        unit_id=unit_pcs.id,
        default_bin_id=bin_obj.id,
        min_quantity=Decimal("2.00"),
        is_stocked=True,
        track_expiration=True,
        is_active=True,
    )
    db.session.add(item)
    db.session.commit()

    client.post("/login", data={"username": "v982_admin", "password": "pass123"})

    # 1. Default EN mode — clean English headings (no stray Hungarian)
    inv_en = client.get("/inventory/").data.decode("utf-8")
    assert "Inventory Management" in inv_en
    assert "Track Expiration Date" in inv_en
    assert "Lejárati idő kezelt" not in inv_en

    stock_en = client.get("/inventory/stock").data.decode("utf-8")
    assert "Stock Dashboard" in stock_en
    assert "Active Inventory Batches" in stock_en
    assert "(Leltár)" not in stock_en

    st_en = client.get(f"/inventory/stocktake?bin_id={bin_obj.id}").data.decode("utf-8")
    assert "Bin Stocktake &amp; Reconciliation" in st_en

    hist_en = client.get("/inventory/history").data.decode("utf-8")
    assert "Transaction History (Audit Log)" in hist_en

    # 2. Switch user language to Hungarian ("hu")
    client.post("/settings", data={"language": "hu"}, follow_redirects=True)

    inv_hu = client.get("/inventory/").data.decode("utf-8")
    assert "Készletkezelés" in inv_hu
    assert "Lejárati idő kezelése" in inv_hu

    stock_hu = client.get("/inventory/stock").data.decode("utf-8")
    assert "Készlet áttekintés" in stock_hu
    assert "Aktív készlettételek" in stock_hu

    st_hu = client.get(f"/inventory/stocktake?bin_id={bin_obj.id}").data.decode("utf-8")
    assert "Polcleltár és egyeztetés" in st_hu

    hist_hu = client.get("/inventory/history").data.decode("utf-8")
    assert "Mozgásnapló (Audit napló)" in hist_hu

    # Localized flash on receiving stock in Hungarian mode
    rec_hu = client.post(
        "/inventory/stock/receive",
        data={"item_id": str(item.id), "bin_id": str(bin_obj.id), "quantity": "3"},
        follow_redirects=True,
    ).data.decode("utf-8")
    assert "Készlet sikeresen bevételezve." in rec_hu
