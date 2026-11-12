"""Integration tests for Desktop Quick Command Center quick capture routes (v5.11.0)."""
from decimal import Decimal
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.finance import FinanceCategory, Payee, Transaction, Wallet
from app.models.inventory import (
    InventoryBatch,
    InventoryBin,
    InventoryItem,
    InventoryLocation,
    InventoryUnit,
)
from app.models.shopping import ShoppingList, ShoppingListItem
from app.models.task import TaskItem, TaskProject
from app.models.user import User


def test_quick_command_center_capture_routes(client, app):
    """Verify quick capture routes for tasks, finance, shopping list, and stock receive."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="qcc_admin", display_name="QCC Admin", is_admin=True)
    admin.set_password("pass123")

    wallet = Wallet(
        name="QCC Wallet",
        currency_code="HUF",
        initial_balance=Decimal("20000.00"),
        owner=admin,
    )
    payee = Payee(name="QCC Store", category_type="MERCHANT")
    cat = FinanceCategory(name="QCC Groceries", type="EXPENSE")
    project = TaskProject(code="QCC", name="QCC Project")
    slist = ShoppingList(name="QCC List")
    loc = InventoryLocation(code="QCCL", name="QCC Pantry")
    bin_obj = InventoryBin(location=loc, name="QCC Shelf")
    unit = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs")) or InventoryUnit(
        code="pcs", name="Pieces", allow_decimals=False
    )

    db.session.add_all([admin, wallet, payee, cat, project, slist, loc, bin_obj, unit])
    db.session.commit()

    inv_item = InventoryItem(
        name="QCC Milk",
        unit_id=unit.id,
        is_stocked=True,
        min_quantity=Decimal("1"),
    )
    db.session.add(inv_item)
    db.session.commit()

    # Assign user defaults & pending rules
    admin.default_wallet_id = wallet.id
    admin.default_payee_id = payee.id
    admin.default_category_id = cat.id
    admin.default_project_id = project.id
    admin.default_shopping_list_id = slist.id
    admin.default_bin_id = bin_obj.id
    admin.quick_task_pending = True
    admin.quick_transaction_pending = True
    admin.quick_receive_pending = True
    db.session.commit()

    client.post("/login", data={"username": "qcc_admin", "password": "pass123"})

    # 1. Test Quick Task Capture with next redirect
    task_resp = client.post(
        "/tasks/quick-add",
        data={"title": "QCC Test Task", "next": "/"},
        follow_redirects=True,
    )
    assert task_resp.status_code == 200
    task = db.session.scalar(db.select(TaskItem).filter_by(title="QCC Test Task"))
    assert task is not None
    assert task.project_id == project.id
    assert any(t.name == "Pending Review" for t in task.tags)

    # 2. Test Quick Shopping Item Addition with next redirect
    shop_resp = client.post(
        "/shopping/lists/quick-add",
        data={"item_name": "QCC Bananas", "next": "/"},
        follow_redirects=True,
    )
    assert shop_resp.status_code == 200
    s_item = db.session.scalar(
        db.select(ShoppingListItem)
        .join(ShoppingListItem.item)
        .filter(
            ShoppingListItem.list_id == slist.id,
            InventoryItem.name == "QCC Bananas",
        )
    )
    assert s_item is not None
    assert s_item.status == "NEEDED"

    # 3. Test Quick Expense / Transaction Capture with defaults & pending review
    txn_resp = client.post(
        "/finance/transactions/quick-add",
        data={"total_amount": "1500.00", "next": "/"},
        follow_redirects=True,
    )
    assert txn_resp.status_code == 200
    txn = db.session.scalar(db.select(Transaction).order_by(Transaction.id.desc()))
    assert txn is not None
    assert txn.total_amount == Decimal("1500.00")
    assert txn.source_wallet_id == wallet.id
    assert txn.payee_id == payee.id
    assert txn.is_pending_review is True
    assert len(txn.splits) == 1
    assert txn.splits[0].category_id == cat.id

    # 4. Test Quick Receive Stock into default bin
    rec_resp = client.post(
        "/inventory/quick-receive",
        data={"item_id": str(inv_item.id), "quantity": "3", "next": "/"},
        follow_redirects=True,
    )
    assert rec_resp.status_code == 200
    batch = db.session.scalar(
        db.select(InventoryBatch).filter_by(item_id=inv_item.id, bin_id=bin_obj.id)
    )
    assert batch is not None
    assert batch.quantity == Decimal("3.00")
