"""Integration tests for v9.6.2: Stock Dashboard low-stock alert rows, thumbnails + lightbox, and aligned single-row actions."""
from decimal import Decimal
from app.cli import ensure_currencies_and_countries, ensure_default_apps, ensure_default_units
from app.extensions import db
from app.models.inventory import InventoryBin, InventoryItem, InventoryLocation, InventoryUnit
from app.models.user import User
from app.services.inventory_service import receive_stock


def test_v962_stock_dashboard_alerts_content_thumbnails_and_uniform_actions(client, app):
    """Verify Low-Stock Alerts collapse renders alert rows with proper row spacing, thumbnails, lightbox modal, and uniform action buttons."""
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="v962_admin", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")

    loc = InventoryLocation(code="LIVING62", name="Nappali")
    bin_main = InventoryBin(location=loc, name="Gardrób teteje")
    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))

    db.session.add_all([admin, loc, bin_main])
    db.session.flush()

    toy = InventoryItem(
        name="Domino Junior",
        unit_id=unit_pcs.id,
        default_bin_id=bin_main.id,
        min_quantity=Decimal("3.00"),
        is_stocked=True,
        is_active=True,
    )
    db.session.add(toy)
    db.session.commit()

    receive_stock(item_id=toy.id, bin_id=bin_main.id, quantity=Decimal("1"))

    client.post("/login", data={"username": "v962_admin", "password": "pass123"})

    resp = client.get("/inventory/stock")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")

    # 1. Alerts row has proper spacing wrapper and actual low-stock item content inside #lowStockAlertsCollapse
    assert '<div class="row g-4 mb-4">' in html
    collapse_start = html.index('id="lowStockAlertsCollapse"')
    collapse_slice = html[collapse_start:collapse_start + 1500]
    assert "Domino Junior" in collapse_slice
    assert "-2.00 pcs" in collapse_slice

    # 2. Item thumbnails and lightbox modal are rendered on Stock Dashboard
    assert "itemImageLightboxModal" in html
    assert f"/attachments/item-thumbnail/{toy.id}" in html or "bi-image" in html

    # 3. Uniform single-row icon action buttons and valid Transfer modal body markup
    assert "stock-action-btn" in html
    assert "flex-nowrap" in html
    assert "< class=\"modal-body\">" not in html
