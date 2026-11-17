"""Integration tests for v8.1.0 Catalog Item Searchable Select across Desktop, Shopping Lists, and Stock Dashboard."""
from decimal import Decimal
from app.cli import ensure_currencies_and_countries, ensure_default_apps, ensure_default_units
from app.extensions import db
from app.models.inventory import InventoryBin, InventoryItem, InventoryLocation, InventoryUnit
from app.models.shopping import ShoppingList, ShoppingListItem
from app.models.user import User


def test_v810_catalog_item_searchable_select_on_desktop_shopping_and_stock(client, app):
    """Verify catalog item Searchable Select widgets on Desktop QCC, /shopping/lists, and /inventory/stock."""
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="v810_admin", display_name="v8.1 Admin", is_admin=True)
    admin.set_password("pass123")

    slist = ShoppingList(name="Weekly Family List", status="ACTIVE")
    loc = InventoryLocation(code="PANTRY", name="Main Pantry")
    bin_obj = InventoryBin(location=loc, name="Top Shelf")
    db.session.add_all([admin, slist, loc, bin_obj])
    db.session.flush()

    admin.default_shopping_list_id = slist.id
    admin.default_bin_id = bin_obj.id

    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))
    coffee = InventoryItem(
        name="Espresso Beans 1kg",
        unit_id=unit_pcs.id,
        is_stocked=True,
        is_active=True,
    )
    db.session.add(coffee)
    db.session.commit()

    client.post("/login", data={"username": "v810_admin", "password": "pass123"})

    # 1. Verify Desktop Quick Shopping renders the new 'qcc_shopping_item' Searchable Select with catalog items
    desk_resp = client.get("/")
    assert desk_resp.status_code == 200
    assert b"qcc_shopping_item_container" in desk_resp.data
    assert b"Espresso Beans 1kg" in desk_resp.data

    # 2. Submit Quick Shopping using selected catalog item_id
    q_add_resp = client.post(
        "/shopping/lists/quick-add",
        data={
            "item_id": str(coffee.id),
            "item_name": "Espresso Beans 1kg (pcs)",
            "quantity": "2",
            "list_id": str(slist.id),
            "next": "/",
        },
        follow_redirects=True,
    )
    assert q_add_resp.status_code == 200
    line = db.session.scalar(
        db.select(ShoppingListItem).filter_by(list_id=slist.id, item_id=coffee.id)
    )
    assert line is not None
    assert line.planned_quantity == Decimal("2")

    # 3. Verify /shopping/lists renders 'shopping_add_item' and 'shopping_add_store' Searchable Selects
    lists_resp = client.get(f"/shopping/lists?list_id={slist.id}")
    assert lists_resp.status_code == 200
    assert b"shopping_add_item_container" in lists_resp.data
    assert b"shopping_add_store_container" in lists_resp.data

    # 4. Verify /inventory/stock renders 'receive_stock_item' and 'receive_stock_bin' Searchable Selects
    stock_resp = client.get("/inventory/stock")
    assert stock_resp.status_code == 200
    assert b"receive_stock_item_container" in stock_resp.data
    assert b"receive_stock_bin_container" in stock_resp.data
