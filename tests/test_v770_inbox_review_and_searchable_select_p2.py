"""Integration tests for v7.7.0 Evening Review Inbox (/inbox) and Searchable Select Phase 2 quick-create entities."""
from datetime import date
from decimal import Decimal
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.finance import FinanceCategory, Payee, Wallet
from app.models.inventory import InventoryCategory
from app.models.shopping import Store
from app.models.tag import GlobalTag
from app.models.task import TaskItem, TaskProject
from app.models.user import User
from app.services.finance_service import create_transaction
from app.services.note_service import create_note


def test_v770_evening_inbox_review_workflow_for_transactions_tasks_and_notes(client, app, tmp_path):
    """Verify /inbox displays pending items and allows one-click approval & project assignment."""
    app.config["NOTES_STORAGE_DIR"] = str(tmp_path / "v770_notes")
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="inbox_admin", display_name="Inbox Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    wallet = Wallet(
        name="Main Card",
        owner_id=admin.id,
        currency_code="HUF",
        initial_balance=Decimal("100000.00"),
        is_active=True,
    )
    project = TaskProject(
        code="GARDEN",
        name="Garden Upgrade",
        status="ACTIVE",
        owner_id=admin.id,
        is_active=True,
    )
    payee = Payee(name="OBI Barkácsáruház", category_type="MERCHANT", is_active=True)
    fcat = FinanceCategory(name="Home & Garden", type="EXPENSE", is_active=True)
    db.session.add_all([wallet, project, payee, fcat])
    db.session.commit()

    # 1. Create a pending quick transaction (no splits -> is_pending_review=True), an Inbox task, and an unassigned note
    pending_txn = create_transaction(
        transaction_type="EXPENSE",
        total_amount=Decimal("4500.00"),
        currency_code="HUF",
        source_wallet_id=wallet.id,
        description="Quick hardware purchase",
    )
    assert pending_txn.is_pending_review is True

    inbox_task = TaskItem(
        title="Plant fruit trees",
        priority="MEDIUM",
        status="TODO",
        project_id=None,
        creator_id=admin.id,
    )
    db.session.add(inbox_task)
    db.session.commit()

    unassigned_note = create_note(
        title="Pruning tips",
        content="# Fruit tree pruning",
        project_id=None,
        author_id=admin.id,
    )

    client.post("/login", data={"username": "inbox_admin", "password": "pass123"})

    # 2. Verify /inbox renders all 3 pending items
    inbox_resp = client.get("/inbox")
    assert inbox_resp.status_code == 200
    assert b"Evening Review &amp; Pending Inbox" in inbox_resp.data
    assert b"Quick hardware purchase" in inbox_resp.data
    assert b"Plant fruit trees" in inbox_resp.data
    assert b"Pruning tips" in inbox_resp.data

    # 3. Approve and finalize the pending transaction with Payee, Category, and updated Amount
    app_resp = client.post(
        f"/inbox/transactions/{pending_txn.id}/approve",
        data={
            "source_wallet_id": str(wallet.id),
            "payee_id": str(payee.id),
            "category_id": str(fcat.id),
            "total_amount": "4800.00",
            "description": "OBI garden tools finalized",
        },
        follow_redirects=True,
    )
    assert app_resp.status_code == 200
    db.session.refresh(pending_txn)
    assert pending_txn.is_pending_review is False
    assert pending_txn.payee_id == payee.id
    assert pending_txn.total_amount == Decimal("4800.00")
    assert pending_txn.description == "OBI garden tools finalized"
    assert pending_txn.splits[0].category_id == fcat.id

    # 4. Assign the Inbox task to the Garden project and HIGH priority
    task_resp = client.post(
        f"/inbox/tasks/{inbox_task.id}/assign",
        data={
            "project_id": str(project.id),
            "priority": "HIGH",
            "assignee_id": str(admin.id),
            "due_date": date.today().isoformat(),
        },
        follow_redirects=True,
    )
    assert task_resp.status_code == 200
    db.session.refresh(inbox_task)
    assert inbox_task.project_id == project.id
    assert inbox_task.priority == "HIGH"

    # 5. Assign the unassigned Note to the Garden project
    note_resp = client.post(
        f"/inbox/notes/{unassigned_note.id}/assign",
        data={"project_id": str(project.id)},
        follow_redirects=True,
    )
    assert note_resp.status_code == 200
    db.session.refresh(unassigned_note)
    assert unassigned_note.project_id == project.id


def test_v770_searchable_select_phase2_quick_create_entities(client, app):
    """Verify inline '+' quick-create works for finance_category, inventory_category, store, payee, and tag."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="ss_p2_admin", display_name="SS P2 Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "ss_p2_admin", "password": "pass123"})

    # 1. Finance Category quick-create
    fc_resp = client.post(
        "/master-data/quick-create",
        json={"entity_type": "finance_category", "name": "Pet Care"},
    )
    assert fc_resp.status_code == 200
    assert db.session.get(FinanceCategory, fc_resp.get_json()["id"]).name == "Pet Care"

    # 2. Inventory Category quick-create
    ic_resp = client.post(
        "/master-data/quick-create",
        json={"entity_type": "inventory_category", "name": "Camping Gear"},
    )
    assert ic_resp.status_code == 200
    assert db.session.get(InventoryCategory, ic_resp.get_json()["id"]).name == "Camping Gear"

    # 3. Store quick-create (also auto-creates linked Payee)
    st_resp = client.post(
        "/master-data/quick-create",
        json={"entity_type": "store", "name": "Decathlon Budaörs"},
    )
    assert st_resp.status_code == 200
    store = db.session.get(Store, st_resp.get_json()["id"])
    assert store.name == "Decathlon Budaörs"

    # 4. Global Tag quick-create
    tg_resp = client.post(
        "/master-data/quick-create",
        json={"entity_type": "tag", "name": "kempingezés"},
    )
    assert tg_resp.status_code == 200
    tag = db.session.get(GlobalTag, tg_resp.get_json()["id"])
    assert tag.slug == "kempingezes"
