"""Unit and integration tests for currencies/countries, stores, unified catalog, shopping lists, and edit routes (v3.1.0 - v4.0.0)."""
from decimal import Decimal
import pytest
from sqlalchemy.exc import IntegrityError
from app.cli import (
    ensure_currencies_and_countries,
    ensure_default_apps,
    ensure_default_units,
)
from app.extensions import db
from app.models.inventory import (
    InventoryBatch,
    InventoryBin,
    InventoryCategory,
    InventoryItem,
    InventoryLocation,
    InventoryUnit,
)
from app.models.shopping import (
    Country,
    Currency,
    ShoppingList,
    ShoppingListItem,
    Store,
    StoreCategory,
)
from app.models.user import User
from app.services.shopping_service import create_store, set_store_category_order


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

    sc1 = StoreCategory(store_id=store_hu.id, category_id=cat_bakery.id, aisle_order=10)
    sc2 = StoreCategory(store_id=store_hu.id, category_id=cat_dairy.id, aisle_order=20)
    sc3 = StoreCategory(store_id=store_ro.id, category_id=cat_dairy.id, aisle_order=10)
    db.session.add_all([sc1, sc2, sc3])
    db.session.commit()

    sc_dup = StoreCategory(store_id=store_hu.id, category_id=cat_bakery.id, aisle_order=99)
    db.session.add(sc_dup)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()

    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))
    milk = InventoryItem(
        name="UHT Milk",
        category_id=cat_dairy.id,
        unit_id=unit_pcs.id,
        is_stocked=True,
    )
    croissant = InventoryItem(
        name="Hot Croissant",
        category_id=cat_bakery.id,
        unit_id=unit_pcs.id,
        is_stocked=False,
    )
    db.session.add_all([milk, croissant])
    db.session.commit()

    shop_list = ShoppingList(name="Weekend Shopping", default_store_id=store_hu.id)
    db.session.add(shop_list)
    db.session.flush()

    li1 = ShoppingListItem(
        list_id=shop_list.id, item_id=milk.id, planned_quantity=Decimal("6")
    )
    li2 = ShoppingListItem(
        list_id=shop_list.id, item_id=croissant.id, planned_quantity=Decimal("4")
    )
    db.session.add_all([li1, li2])
    db.session.commit()

    assert len(shop_list.items) == 2
    assert milk.is_stocked is True
    assert croissant.is_stocked is False


def test_shopping_blueprint_stores_add_and_edit_routes(client, app):
    """Verify /shopping stores dashboard access, store creation, and store edit route."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="shop_admin", display_name="Shop Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "shop_admin", "password": "pass123"})

    resp = client.get("/shopping")
    assert resp.status_code == 200
    assert b"Aisle Routing" in resp.data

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

    # Test store edit route (/shopping/stores/<id>/edit)
    dm_store = db.session.scalar(db.select(Store).filter_by(code="DM-HU"))
    assert dm_store is not None

    edit_store_resp = client.post(
        f"/shopping/stores/{dm_store.id}/edit",
        data={
            "name": "dm Drogerie Markt HU",
            "country_code": "HU",
            "currency_code": "EUR",
            "city_or_address": "Debrecen",
            "color_code": "#198754",
            "icon_class": "bi-shop",
            "is_active": "1",
        },
        follow_redirects=True,
    )
    assert edit_store_resp.status_code == 200
    db.session.refresh(dm_store)
    assert dm_store.name == "dm Drogerie Markt HU"
    assert dm_store.currency_code == "EUR"
    assert dm_store.city_or_address == "Debrecen"


def test_unified_catalog_add_edit_stocked_filter_and_searchable_select(client, app):
    """Verify v3.4.0 unified catalog add/edit routes, stocked filtering on /inventory/stock, and searchable picker."""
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

    # 3. Verify /inventory/stock includes the stocked item in its searchable select, but NOT the non-stocked item
    stock_page = client.get("/inventory/stock")
    assert stock_page.status_code == 200
    assert b'data-searchable-select="receiveItemSelect"' in stock_page.data
    assert b"AA Alkaline Battery Pack" in stock_page.data
    assert b"Fresh Bouquet of Flowers" not in stock_page.data

    # 4. Edit catalog item via /shopping/catalog/<id>/edit
    battery_item = db.session.scalar(
        db.select(InventoryItem).filter_by(name="AA Alkaline Battery Pack")
    )
    edit_cat_resp = client.post(
        f"/shopping/catalog/{battery_item.id}/edit",
        data={
            "name": "AAA Rechargeable Battery Pack",
            "sku": "BAT-AAA-01",
            "unit_id": str(unit_pcs.id),
            "is_stocked": "1",
            "min_quantity": "4",
            "notes": "For remote controls",
        },
        follow_redirects=True,
    )
    assert edit_cat_resp.status_code == 200
    db.session.refresh(battery_item)
    assert battery_item.name == "AAA Rechargeable Battery Pack"
    assert battery_item.sku == "BAT-AAA-01"
    assert battery_item.min_quantity == Decimal("4")


def test_in_store_shopping_list_workflow_edit_and_checkout_routes(client, app):
    """Verify v4.0.0 /shopping/lists In-Store filtering, list/item edit routes, uncategorized switch, and checkout."""
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="list_admin", display_name="List Admin", is_admin=True)
    admin.set_password("pass123")
    loc = InventoryLocation(code="KIT", name="Kitchen")
    bin_obj = InventoryBin(location=loc, name="Pantry Shelf")
    cat_dairy = InventoryCategory(name="Dairy", color_code="#0dcaf0")
    cat_tools = InventoryCategory(name="Hardware", color_code="#fd7e14")
    db.session.add_all([admin, loc, bin_obj, cat_dairy, cat_tools])
    db.session.commit()

    store_ro = create_store(code="AUCHAN-RO", name="Auchan Oradea", country_code="RO")
    set_store_category_order(
        store_ro.id, cat_dairy.id, aisle_order=10, aisle_label="Aisle 1"
    )

    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))
    milk = InventoryItem(
        name="Romanian Milk",
        category_id=cat_dairy.id,
        unit_id=unit_pcs.id,
        is_stocked=True,
        default_bin_id=bin_obj.id,
    )
    hammer = InventoryItem(
        name="Steel Hammer",
        category_id=cat_tools.id,
        unit_id=unit_pcs.id,
        is_stocked=True,
        default_bin_id=bin_obj.id,
    )
    napkins = InventoryItem(
        name="Paper Napkins",
        category_id=None,
        unit_id=unit_pcs.id,
        is_stocked=False,
    )
    db.session.add_all([milk, hammer, napkins])
    db.session.commit()

    client.post("/login", data={"username": "list_admin", "password": "pass123"})

    # 1. Open /shopping/lists (auto-creates General Shopping List) and test editing the list itself
    resp = client.get("/shopping/lists")
    assert resp.status_code == 200
    slist = db.session.scalar(db.select(ShoppingList))
    assert slist is not None

    edit_list_resp = client.post(
        f"/shopping/lists/{slist.id}/edit",
        data={
            "name": "Oradea Mega Trip",
            "default_store_id": str(store_ro.id),
            "status": "ACTIVE",
            "inline_tags": "Romania, Monthly",
        },
        follow_redirects=True,
    )
    assert edit_list_resp.status_code == 200
    db.session.refresh(slist)
    assert slist.name == "Oradea Mega Trip"
    assert slist.default_store_id == store_ro.id

    # 2. Add Milk (Dairy), Hammer (Hardware), and Napkins (Uncategorized) onto the list
    for item in (milk, hammer, napkins):
        client.post(
            f"/shopping/lists/{slist.id}/items/add",
            data={"item_id": str(item.id), "planned_quantity": "3"},
            follow_redirects=True,
        )

    # 3. Test editing a shopping list line item (/shopping/items/<id>/edit)
    milk_line = db.session.scalar(
        db.select(ShoppingListItem).filter_by(list_id=slist.id, item_id=milk.id)
    )
    edit_line_resp = client.post(
        f"/shopping/items/{milk_line.id}/edit",
        data={
            "planned_quantity": "5",
            "unit_price": "7.50",
            "note": "3.5% fat",
            "inline_tags": "Cold, Fresh",
        },
        follow_redirects=True,
    )
    assert edit_line_resp.status_code == 200
    db.session.refresh(milk_line)
    assert milk_line.planned_quantity == Decimal("5")
    assert milk_line.unit_price == Decimal("7.50")
    assert milk_line.note == "3.5% fat"

    # Helper to extract only the shopping list table body (excluding modal dropdown options)
    def _extract_tbody(html_bytes: bytes) -> bytes:
        start = html_bytes.find(b"<tbody>")
        end = html_bytes.find(b"</tbody>")
        return html_bytes[start:end] if start != -1 and end != -1 else html_bytes

    # 4. Filter In-Store for Auchan RO with show_uncategorized=0 -> ONLY Milk should appear in table!
    resp_ro_strict = client.get(
        f"/shopping/lists?list_id={slist.id}&store_id={store_ro.id}&show_uncategorized=0"
    )
    assert resp_ro_strict.status_code == 200
    tbody_strict = _extract_tbody(resp_ro_strict.data)
    assert b"Romanian Milk" in tbody_strict
    assert b"Steel Hammer" not in tbody_strict
    assert b"Paper Napkins" not in tbody_strict

    # 5. Filter In-Store for Auchan RO with show_uncategorized=1 -> Milk AND Paper Napkins appear in table
    resp_ro_uncat = client.get(
        f"/shopping/lists?list_id={slist.id}&store_id={store_ro.id}&show_uncategorized=1"
    )
    assert resp_ro_uncat.status_code == 200
    tbody_uncat = _extract_tbody(resp_ro_uncat.data)
    assert b"Romanian Milk" in tbody_uncat
    assert b"Paper Napkins" in tbody_uncat
    assert b"Steel Hammer" not in tbody_uncat

    # 6. Toggle Milk and Napkins into cart and run Checkout -> Milk (qty 5) goes into InventoryBatch!
    napkin_line = db.session.scalar(
        db.select(ShoppingListItem).filter_by(list_id=slist.id, item_id=napkins.id)
    )
    client.post(f"/shopping/items/{milk_line.id}/toggle", follow_redirects=True)
    client.post(f"/shopping/items/{napkin_line.id}/toggle", follow_redirects=True)

    checkout_resp = client.post(
        f"/shopping/lists/{slist.id}/checkout",
        follow_redirects=True,
    )
    assert checkout_resp.status_code == 200
    assert b"1 stocked item(s) received into Inventory" in checkout_resp.data

    batch = db.session.scalar(db.select(InventoryBatch).filter_by(item_id=milk.id))
    assert batch is not None
    assert batch.quantity == Decimal("5")

def test_shopping_checkout_creates_finance_transaction_with_auto_splits(client, app):
    """Verify v5.4.0 checkout records Inventory batches AND a split Finance transaction."""
    from app.models.finance import Payee, Transaction, Wallet
    from app.services.finance_service import get_wallet_current_balance

    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="chk_fin_admin", display_name="Checkout Fin Admin", is_admin=True)
    admin.set_password("pass123")
    loc = InventoryLocation(code="GAR2", name="Garage Storage")
    bin_obj = InventoryBin(location=loc, name="Main Shelf")
    cat_food = InventoryCategory(name="Groceries Checkout", color_code="#198754")
    cat_chem = InventoryCategory(name="Household Checkout", color_code="#0dcaf0")
    wallet = Wallet(name="Family Card HUF", currency_code="HUF", initial_balance=Decimal("100000.00"), owner=admin)
    db.session.add_all([admin, loc, bin_obj, cat_food, cat_chem, wallet])
    db.session.commit()

    store_hu = create_store(code="LIDL-HU", name="Lidl Magyarország", country_code="HU")
    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))

    bread = InventoryItem(
        name="Artisan Bread",
        category_id=cat_food.id,
        unit_id=unit_pcs.id,
        is_stocked=False,
    )
    soap = InventoryItem(
        name="Liquid Soap",
        category_id=cat_chem.id,
        unit_id=unit_pcs.id,
        is_stocked=True,
        default_bin_id=bin_obj.id,
    )
    db.session.add_all([bread, soap])
    db.session.commit()

    slist = ShoppingList(name="Lidl Weekly Run", default_store_id=store_hu.id)
    db.session.add(slist)
    db.session.flush()

    # 2x Bread @ 1000 HUF = 2000 HUF (Groceries)
    # 1x Soap @ 1500 HUF = 1500 HUF (Household)
    l1 = ShoppingListItem(
        list_id=slist.id,
        item_id=bread.id,
        planned_quantity=Decimal("2"),
        unit_price=Decimal("1000.00"),
        status="IN_CART",
    )
    l2 = ShoppingListItem(
        list_id=slist.id,
        item_id=soap.id,
        planned_quantity=Decimal("1"),
        unit_price=Decimal("1500.00"),
        status="IN_CART",
    )
    db.session.add_all([l1, l2])
    db.session.commit()

    client.post("/login", data={"username": "chk_fin_admin", "password": "pass123"})

    resp = client.post(
        f"/shopping/lists/{slist.id}/checkout",
        data={
            "wallet_id": str(wallet.id),
            "store_id": str(store_hu.id),
            "paid_amount": "3500.00",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Finance expense recorded!" in resp.data

    # Verify wallet balance decreased by 3500 HUF
    assert get_wallet_current_balance(wallet.id) == Decimal("96500.00")

    # Verify Payee was auto-created and linked to store
    payee = db.session.scalar(db.select(Payee).filter_by(store_id=store_hu.id))
    assert payee is not None
    assert payee.name == "Lidl Magyarország"

    # Verify Transaction and its 2 automatic category splits
    txn = db.session.scalar(db.select(Transaction).filter_by(source_wallet_id=wallet.id))
    assert txn is not None
    assert txn.total_amount == Decimal("3500.00")
    assert txn.is_split is True
    assert txn.is_pending_review is False
    assert len(txn.splits) == 2

def test_shopping_checkout_without_prices_creates_pending_multi_split_transaction(client, app):
    """Verify checkout of 1 stocked and 1 non-stocked item without prices creates a 2-line pending Finance transaction."""
    from app.models.finance import Transaction, Wallet

    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="pending_chk_admin", display_name="Pending Checkout Admin", is_admin=True)
    admin.set_password("pass123")
    loc = InventoryLocation(code="PAN2", name="Pantry 2")
    bin_obj = InventoryBin(location=loc, name="Shelf A")
    cat_dairy = InventoryCategory(name="Dairy Pending", color_code="#0dcaf0")
    cat_bakery = InventoryCategory(name="Bakery Pending", color_code="#ffc107")
    wallet = Wallet(name="Main HUF", currency_code="HUF", initial_balance=Decimal("50000.00"), owner=admin)
    db.session.add_all([admin, loc, bin_obj, cat_dairy, cat_bakery, wallet])
    db.session.commit()

    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))

    milk = InventoryItem(
        name="Milk 1L",
        category_id=cat_dairy.id,
        unit_id=unit_pcs.id,
        is_stocked=True,
        default_bin_id=bin_obj.id,
    )
    rolls = InventoryItem(
        name="Fresh Rolls",
        category_id=cat_bakery.id,
        unit_id=unit_pcs.id,
        is_stocked=False,
    )
    db.session.add_all([milk, rolls])
    db.session.commit()

    slist = ShoppingList(name="Quick Evening Run")
    db.session.add(slist)
    db.session.flush()

    # Neither item has unit_price set
    l1 = ShoppingListItem(list_id=slist.id, item_id=milk.id, planned_quantity=Decimal("2"), status="IN_CART")
    l2 = ShoppingListItem(list_id=slist.id, item_id=rolls.id, planned_quantity=Decimal("4"), status="IN_CART")
    db.session.add_all([l1, l2])
    db.session.commit()

    client.post("/login", data={"username": "pending_chk_admin", "password": "pass123"})

    # Checkout without paid_amount
    resp = client.post(
        f"/shopping/lists/{slist.id}/checkout",
        data={"wallet_id": str(wallet.id), "paid_amount": ""},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Finance expense recorded!" in resp.data

    # Verify a pending transaction with 2 split rows was created
    txn = db.session.scalar(db.select(Transaction).filter_by(source_wallet_id=wallet.id))
    assert txn is not None
    assert txn.is_pending_review is True
    assert txn.is_split is True
    assert len(txn.splits) == 2

    # Now detail/price the 2 splits in Finance ( leaving total_amount=0 so it auto-sums to 1800 )
    split_cats = [str(sp.category_id) for sp in txn.splits]
    split_descs = [sp.description for sp in txn.splits]
    edit_resp = client.post(
        f"/finance/transactions/{txn.id}/edit",
        data={
            "transaction_type": "EXPENSE",
            "total_amount": "0.00",
            "currency_code": "HUF",
            "source_wallet_id": str(wallet.id),
            "description": txn.description,
            "split_category_id": split_cats,
            "split_amount": ["1000.00", "800.00"],
            "split_description": split_descs,
        },
        follow_redirects=True,
    )
    assert edit_resp.status_code == 200
    db.session.refresh(txn)
    assert txn.total_amount == Decimal("1800.00")
    assert txn.is_pending_review is False

def test_shopping_checkout_without_prices_creates_pending_category_grouped_splits(client, app):
    """Verify checkout groups items by category, lists items in split description, and closes when category amounts are set."""
    from app.models.finance import Transaction, Wallet

    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="pending_chk_admin", display_name="Pending Checkout Admin", is_admin=True)
    admin.set_password("pass123")
    loc = InventoryLocation(code="PAN2", name="Pantry 2")
    bin_obj = InventoryBin(location=loc, name="Shelf A")
    cat_dairy = InventoryCategory(name="Dairy Pending", color_code="#0dcaf0")
    cat_bakery = InventoryCategory(name="Bakery Pending", color_code="#ffc107")
    wallet = Wallet(name="Main HUF", currency_code="HUF", initial_balance=Decimal("50000.00"), owner=admin)
    db.session.add_all([admin, loc, bin_obj, cat_dairy, cat_bakery, wallet])
    db.session.commit()

    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))

    milk = InventoryItem(
        name="Milk 1L",
        category_id=cat_dairy.id,
        unit_id=unit_pcs.id,
        is_stocked=True,
        default_bin_id=bin_obj.id,
    )
    butter = InventoryItem(
        name="Butter",
        category_id=cat_dairy.id,
        unit_id=unit_pcs.id,
        is_stocked=True,
        default_bin_id=bin_obj.id,
    )
    rolls = InventoryItem(
        name="Fresh Rolls",
        category_id=cat_bakery.id,
        unit_id=unit_pcs.id,
        is_stocked=False,
    )
    db.session.add_all([milk, butter, rolls])
    db.session.commit()

    slist = ShoppingList(name="Quick Evening Run")
    db.session.add(slist)
    db.session.flush()

    # 3 items across 2 categories, none priced
    l1 = ShoppingListItem(list_id=slist.id, item_id=milk.id, planned_quantity=Decimal("2"), status="IN_CART")
    l2 = ShoppingListItem(list_id=slist.id, item_id=butter.id, planned_quantity=Decimal("1"), status="IN_CART")
    l3 = ShoppingListItem(list_id=slist.id, item_id=rolls.id, planned_quantity=Decimal("4"), status="IN_CART")
    db.session.add_all([l1, l2, l3])
    db.session.commit()

    client.post("/login", data={"username": "pending_chk_admin", "password": "pass123"})

    # Checkout without paid_amount
    resp = client.post(
        f"/shopping/lists/{slist.id}/checkout",
        data={"wallet_id": str(wallet.id), "paid_amount": ""},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Finance expense recorded!" in resp.data

    # Verify a pending transaction with 2 category-grouped split rows was created (even though 3 items were bought)
    txn = db.session.scalar(db.select(Transaction).filter_by(source_wallet_id=wallet.id))
    assert txn is not None
    assert txn.is_pending_review is True
    assert len(txn.splits) == 2

    descriptions = " | ".join(sp.description for sp in txn.splits)
    assert "Milk 1L (2 pcs), Butter (1 pcs)" in descriptions
    assert "Fresh Rolls (4 pcs)" in descriptions

    # Now enter category totals in Finance (e.g. 1800 for Dairy, 800 for Bakery) -> closes pending status
    split_cats = [str(sp.category_id) for sp in txn.splits]
    split_descs = [sp.description for sp in txn.splits]
    edit_resp = client.post(
        f"/finance/transactions/{txn.id}/edit",
        data={
            "transaction_type": "EXPENSE",
            "total_amount": "0.00",
            "currency_code": "HUF",
            "source_wallet_id": str(wallet.id),
            "description": txn.description,
            "split_category_id": split_cats,
            "split_amount": ["1800.00", "800.00"],
            "split_description": split_descs,
        },
        follow_redirects=True,
    )
    assert edit_resp.status_code == 200
    db.session.refresh(txn)
    assert txn.total_amount == Decimal("2600.00")
    assert txn.is_pending_review is False
    
def test_shopping_list_switcher_dropdown_z_index(client, app):
    """Verify the Shopping Lists header has a high z-index so the Switch List dropdown is not clipped (v5.13.0)."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="zindex_admin", display_name="ZIndex Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "zindex_admin", "password": "pass123"})

    resp = client.get("/shopping/lists")
    assert resp.status_code == 200
    assert b"z-index: 1030;" in resp.data
