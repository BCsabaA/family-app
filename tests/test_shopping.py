"""Unit tests for v3.1.0 JSON-seeded currencies/countries, stores, and shopping models."""
from decimal import Decimal
import pytest
from sqlalchemy.exc import IntegrityError
from app.cli import ensure_currencies_and_countries, ensure_default_apps, ensure_default_units
from app.extensions import db
from app.models.inventory import InventoryCategory, InventoryItem, InventoryUnit
from app.models.shopping import Country, Currency, ShoppingList, ShoppingListItem, Store, StoreCategory
from app.models.user import User


def test_json_currencies_and_countries_seeded(app):
    """Verify currencies.json and countries.json seed properly and idempotently."""
    ensure_default_apps()
    added_curr, added_cnt = ensure_currencies_and_countries()
    assert added_curr >= 4
    assert added_cnt >= 5

    huf = db.session.get(Currency, "HUF")
    ron = db.session.get(Currency, "RON")
    hu = db.session.get(Country, "HU")
    ro = db.session.get(Country, "RO")

    assert huf is not None and huf.symbol == "Ft"
    assert ron is not None and ron.symbol == "lei"
    assert hu is not None and hu.default_currency_code == "HUF"
    assert ro is not None and ro.default_currency_code == "RON"

    # Second run should add 0 duplicates
    added_curr_2, added_cnt_2 = ensure_currencies_and_countries()
    assert added_curr_2 == 0
    assert added_cnt_2 == 0


def test_multi_country_stores_aisle_categories_and_stocked_switch(app):
    """Verify Auchan HU (HUF) & Auchan RO (RON), category aisle ordering, and is_stocked flag."""
    ensure_default_units()
    ensure_currencies_and_countries()

    store_hu = Store(
        code="AUCHAN-HU",
        name="Auchan Magyarország",
        country_code="HU",
        currency_code="HUF",
    )
    store_ro = Store(
        code="AUCHAN-RO",
        name="Auchan România",
        country_code="RO",
        currency_code="RON",
    )
    cat_bakery = InventoryCategory(name="Bakery", color_code="#fd7e14")
    cat_dairy = InventoryCategory(name="Dairy", color_code="#0dcaf0")
    db.session.add_all([store_hu, store_ro, cat_bakery, cat_dairy])
    db.session.commit()

    # Different aisle orders in the two stores
    sc1 = StoreCategory(store_id=store_hu.id, category_id=cat_bakery.id, aisle_order=10)
    sc2 = StoreCategory(store_id=store_hu.id, category_id=cat_dairy.id, aisle_order=20)
    sc3 = StoreCategory(store_id=store_ro.id, category_id=cat_dairy.id, aisle_order=10)
    db.session.add_all([sc1, sc2, sc3])
    db.session.commit()

    # Duplicate category in the same store must fail unique constraint
    sc_dup = StoreCategory(store_id=store_hu.id, category_id=cat_bakery.id, aisle_order=99)
    db.session.add(sc_dup)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()

    # Master catalog items: one stocked (Milk) and one non-stocked (Fresh Croissant)
    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))
    milk = InventoryItem(name="UHT Milk", category_id=cat_dairy.id, unit_id=unit_pcs.id, is_stocked=True)
    croissant = InventoryItem(name="Hot Croissant", category_id=cat_bakery.id, unit_id=unit_pcs.id, is_stocked=False)
    db.session.add_all([milk, croissant])
    db.session.commit()

    shop_list = ShoppingList(name="Weekend Shopping", default_store_id=store_hu.id)
    db.session.add(shop_list)
    db.session.flush()

    li1 = ShoppingListItem(list_id=shop_list.id, item_id=milk.id, planned_quantity=Decimal("6"))
    li2 = ShoppingListItem(list_id=shop_list.id, item_id=croissant.id, planned_quantity=Decimal("4"))
    db.session.add_all([li1, li2])
    db.session.commit()

    assert len(shop_list.items) == 2
    assert milk.is_stocked is True
    assert croissant.is_stocked is False

def test_shopping_blueprint_stores_routes(client, app):
    """Verify /shopping stores dashboard access and store creation route."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="shop_admin", display_name="Shop Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "shop_admin", "password": "pass123"})

    resp = client.get("/shopping")
    assert resp.status_code == 200
    assert b"Stores & Aisle Routing" in resp.data

    add_store_resp = client.post(
        "/shopping/stores/add",
        data={
            "code": "DM-HU",
            "name": "dm Magyarország",
            "country_code": "HU",
            "currency_code": "HUF",
            "city_or_address": "Budapest",
            "color_code": "#ffc107",
            "icon_class": "bi-bag",
        },
        follow_redirects=True,
    )
    assert add_store_resp.status_code == 200
    assert b"dm Magyarorsz" in add_store_resp.data
    assert b"DM-HU" in add_store_resp.data

def test_unified_catalog_stocked_filter_and_searchable_select(client, app):
    """Verify v3.4.0 unified catalog routes, stocked vs non-stocked filtering on /inventory/stock, and searchable picker."""
    from app.models.user import User

    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="cat_admin", display_name="Catalog Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "cat_admin", "password": "pass123"})

    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))

    # 1. Create a non-stocked item via /shopping/catalog/add
    resp_non_stocked = client.post(
        "/shopping/catalog/add",
        data={
            "name": "Fresh Bouquet of Flowers",
            "unit_id": str(unit_pcs.id),
            "is_stocked": "0",
        },
        follow_redirects=True,
    )
    assert resp_non_stocked.status_code == 200
    assert b"Fresh Bouquet of Flowers" in resp_non_stocked.data
    assert b"Shopping-Only" in resp_non_stocked.data

    # 2. Create a stocked item via /shopping/catalog/add
    resp_stocked = client.post(
        "/shopping/catalog/add",
        data={
            "name": "AA Alkaline Battery Pack",
            "unit_id": str(unit_pcs.id),
            "is_stocked": "1",
        },
        follow_redirects=True,
    )
    assert resp_stocked.status_code == 200
    assert b"AA Alkaline Battery Pack" in resp_stocked.data

    # 3. Verify /inventory/stock includes the stocked item in its searchable select, but NOT the non-stocked item!
    stock_page = client.get("/inventory/stock")
    assert stock_page.status_code == 200
    assert b"data-searchable-select=\"receiveItemSelect\"" in stock_page.data
    assert b"AA Alkaline Battery Pack" in stock_page.data
    assert b"Fresh Bouquet of Flowers" not in stock_page.data
