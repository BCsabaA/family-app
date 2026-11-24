"""Integration tests for v9.6.1: Stock Dashboard inventory category filter and default-collapsed Low Stock Alerts panel."""
from decimal import Decimal
from app.cli import ensure_currencies_and_countries, ensure_default_apps, ensure_default_units
from app.extensions import db
from app.models.inventory import (
    InventoryBin,
    InventoryCategory,
    InventoryItem,
    InventoryLocation,
    InventoryUnit,
)
from app.models.user import User
from app.services.inventory_service import receive_stock


def test_v961_stock_category_filter_and_collapsible_low_stock_alerts(client, app):
    """Verify filtering /inventory/stock by InventoryCategory (and uncategorized) plus default-collapsed Low Stock Alerts toggle."""
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="v961_admin", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")

    cat_dairy = InventoryCategory(name="Tejtermék", color_code="#0dcaf0", is_active=True)
    cat_clean = InventoryCategory(name="Tisztítószer", color_code="#20c997", is_active=True)
    loc = InventoryLocation(code="PANTRY61", name="Kamra")
    bin_main = InventoryBin(location=loc, name="Polc 1")
    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))

    db.session.add_all([admin, cat_dairy, cat_clean, loc, bin_main])
    db.session.flush()

    item_dairy = InventoryItem(
        name="Joghurt 450g",
        category_id=cat_dairy.id,
        unit_id=unit_pcs.id,
        default_bin_id=bin_main.id,
        min_quantity=Decimal("5.00"),
        is_stocked=True,
        is_active=True,
    )
    item_clean = InventoryItem(
        name="Mosogatószer",
        category_id=cat_clean.id,
        unit_id=unit_pcs.id,
        default_bin_id=bin_main.id,
        min_quantity=Decimal("3.00"),
        is_stocked=True,
        is_active=True,
    )
    item_uncat = InventoryItem(
        name="Elem AA",
        category_id=None,
        unit_id=unit_pcs.id,
        default_bin_id=bin_main.id,
        min_quantity=Decimal("0.00"),
        is_stocked=True,
        is_active=True,
    )
    db.session.add_all([item_dairy, item_clean, item_uncat])
    db.session.commit()

    # Receive below min_quantity for dairy & clean (2 low-stock items), and normal stock for uncategorized
    receive_stock(item_id=item_dairy.id, bin_id=bin_main.id, quantity=Decimal("1"))
    receive_stock(item_id=item_clean.id, bin_id=bin_main.id, quantity=Decimal("1"))
    receive_stock(item_id=item_uncat.id, bin_id=bin_main.id, quantity=Decimal("4"))

    client.post("/login", data={"username": "v961_admin", "password": "pass123"})

    # 1. Default view: Low Stock Alerts panel is collapsed by default and displays exact count (2)
    base_resp = client.get("/inventory/stock")
    assert base_resp.status_code == 200
    html = base_resp.data.decode("utf-8")
    assert 'id="lowStockAlertsToggleBtn"' in html
    assert 'aria-expanded="false"' in html
    assert 'id="lowStockAlertsCollapse" class="collapse mt-3"' in html
    assert ">2</span>" in html

    # 2. Filter by specific Inventory Category (Tejtermék)
    cat_resp = client.get(f"/inventory/stock?category_id={cat_dairy.id}")
    assert cat_resp.status_code == 200
    cat_html = cat_resp.data.decode("utf-8")
    batches_section = cat_html[cat_html.index("Active Inventory Batches"):]
    tbody_slice = batches_section[batches_section.index("<tbody>"):batches_section.index("</tbody>")]
    assert "Joghurt 450g" in tbody_slice
    assert "Mosogatószer" not in tbody_slice
    assert "Elem AA" not in tbody_slice

    # 3. Filter by Uncategorized items
    uncat_resp = client.get("/inventory/stock?category_id=uncategorized")
    assert uncat_resp.status_code == 200
    uncat_html = uncat_resp.data.decode("utf-8")
    uncat_section = uncat_html[uncat_html.index("Active Inventory Batches"):]
    uncat_tbody = uncat_section[uncat_section.index("<tbody>"):uncat_section.index("</tbody>")]
    assert "Elem AA" in uncat_tbody
    assert "Joghurt 450g" not in uncat_tbody
    assert "Mosogatószer" not in uncat_tbody
