"""Integration tests for v8.4.0 system-wide Searchable Select (+) rollout across Finance, Shopping, Inventory, Tasks, and Settings."""
from decimal import Decimal
from app.cli import ensure_currencies_and_countries, ensure_default_apps, ensure_default_units
from app.extensions import db
from app.models.finance import Wallet
from app.models.inventory import InventoryBatch, InventoryBin, InventoryItem, InventoryLocation, InventoryUnit
from app.models.shopping import ShoppingList
from app.models.task import TaskItem
from app.models.user import User


def test_v840_searchable_select_widgets_across_all_remaining_forms(client, app):
    """Verify Searchable Select widgets render across Finance, Shopping Lists, Catalog, Inventory Stock, Kanban Modals, and Preferences."""
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="v840_admin", display_name="v8.4 Admin", is_admin=True)
    admin.set_password("pass123")

    wallet = Wallet(name="Main Wallet", owner=admin, currency_code="HUF", initial_balance=Decimal("10000.00"))
    slist = ShoppingList(name="Main List", status="ACTIVE")
    loc = InventoryLocation(code="CELLAR", name="Cellar")
    bin_obj = InventoryBin(location=loc, name="Rack 1")
    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))
    item = InventoryItem(name="Sparkling Water", unit_id=unit_pcs.id, is_stocked=True, is_active=True)

    db.session.add_all([admin, wallet, slist, loc, bin_obj, item])
    db.session.flush()

    batch = InventoryBatch(item_id=item.id, bin_id=bin_obj.id, quantity=Decimal("6"))
    task = TaskItem(title="Check Cellar Stock", priority="MEDIUM", status="TODO", creator_id=admin.id)
    db.session.add_all([batch, task])
    db.session.commit()

    client.post("/login", data={"username": "v840_admin", "password": "pass123"})

    # 1. Finance Transactions page: Quick Wallet, Add Txn Source/Target Wallet & Payee
    fin_resp = client.get("/finance/transactions")
    assert fin_resp.status_code == 200
    assert b"fin_quick_wallet_container" in fin_resp.data
    assert b"add_txn_source_wallet_container" in fin_resp.data
    assert b"add_txn_target_wallet_container" in fin_resp.data
    assert b"add_txn_payee_container" in fin_resp.data

    # 2. Shopping Lists page: New/Edit List Default Store, Checkout Fallback Bin & Wallet
    shop_resp = client.get(f"/shopping/lists?list_id={slist.id}")
    assert shop_resp.status_code == 200
    assert b"new_list_default_store_container" in shop_resp.data
    assert b"edit_list_default_store_container" in shop_resp.data
    assert b"checkout_fallback_bin_container" in shop_resp.data
    assert b"checkout_wallet_container" in shop_resp.data

    # 3. Unified Catalog page: Category, Unit, and Default Bin Searchable Selects
    cat_resp = client.get("/shopping/catalog")
    assert cat_resp.status_code == 200
    assert b"cat_add_item_category_container" in cat_resp.data
    assert b"cat_add_item_unit_container" in cat_resp.data
    assert b"cat_add_item_bin_container" in cat_resp.data
    assert f"cat_edit_item_cat_{item.id}_container".encode() in cat_resp.data

    # 4. Inventory Stock Dashboard: Transfer Target Bin Searchable Select
    stk_resp = client.get("/inventory/stock")
    assert stk_resp.status_code == 200
    assert f"transfer_target_bin_{batch.id}_container".encode() in stk_resp.data

    # 5. Kanban Board: Add & Edit Task Project Searchable Selects
    brd_resp = client.get("/tasks/board")
    assert brd_resp.status_code == 200
    assert b"board_add_task_proj_container" in brd_resp.data
    assert f"board_edit_task_proj_{task.id}_container".encode() in brd_resp.data

    # 6. User Preferences (/settings): All 6 default entity Searchable Selects
    set_resp = client.get("/settings")
    assert set_resp.status_code == 200
    assert b"pref_default_wallet_container" in set_resp.data
    assert b"pref_default_project_container" in set_resp.data
    assert b"pref_default_slist_container" in set_resp.data
    assert b"pref_default_bin_container" in set_resp.data
    assert b"pref_default_payee_container" in set_resp.data
    assert b"pref_default_category_container" in set_resp.data
