"""Integration tests for v8.2.0 UI fixes, QCC card order & expense defaults, checklist sorting, and note toolbar."""
from decimal import Decimal
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.finance import FinanceCategory, Payee, Wallet
from app.models.task import TaskItem, TaskSubtask
from app.models.user import User


def test_v820_qcc_order_expense_defaults_kanban_dedup_and_checklist_sorting(client, app):
    """Verify QCC card swap, default payee/category Searchable Selects, Kanban button deduplication, and checklist alphabetical split sorting."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v820_admin", display_name="v8.2 Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.flush()

    wallet = Wallet(
        name="Primary Wallet",
        owner_id=admin.id,
        currency_code="HUF",
        initial_balance=Decimal("50000.00"),
        is_active=True,
    )
    payee = Payee(name="Aldi Supermarket", category_type="MERCHANT", is_active=True)
    fcat = FinanceCategory(name="Groceries", type="EXPENSE", is_active=True)
    db.session.add_all([wallet, payee, fcat])
    db.session.flush()

    admin.default_wallet_id = wallet.id
    admin.default_payee_id = payee.id
    admin.default_category_id = fcat.id

    # Create a task with completed and incomplete subtasks out of alphabetical order
    task = TaskItem(
        title="Checklist Order Test Task",
        priority="MEDIUM",
        status="TODO",
        creator_id=admin.id,
        assignee_id=admin.id,
    )
    db.session.add(task)
    db.session.flush()

    s_done_z = TaskSubtask(task_id=task.id, title="Zebra Completed", is_completed=True, sort_order=1)
    s_done_a = TaskSubtask(task_id=task.id, title="Alpha Completed", is_completed=True, sort_order=2)
    s_todo_m = TaskSubtask(task_id=task.id, title="Mango Todo", is_completed=False, sort_order=3)
    s_todo_b = TaskSubtask(task_id=task.id, title="Banana Todo", is_completed=False, sort_order=4)
    db.session.add_all([s_done_z, s_done_a, s_todo_m, s_todo_b])
    db.session.commit()

    client.post("/login", data={"username": "v820_admin", "password": "pass123"})

    # 1. Verify Desktop QCC card order (Quick Shopping Item before Quick Expense) & Payee/Category Searchable Selects
    desk_resp = client.get("/")
    assert desk_resp.status_code == 200
    html = desk_resp.data.decode("utf-8")
    assert "Quick Shopping Item" in html
    assert html.index("Quick Shopping Item") < html.index("Quick Expense")
    assert "qcc_expense_payee_container" in html
    assert "qcc_expense_category_container" in html
    assert "Aldi Supermarket" in html
    assert "Groceries (EXPENSE)" in html
    # Verify Start menu uses flex-nowrap
    assert "d-flex flex-nowrap align-items-stretch" in html

    # 2. Verify Kanban board has no duplicate checklist buttons and sorts subtasks: incomplete A-Z then completed A-Z
    board_resp = client.get("/tasks/board")
    assert board_resp.status_code == 200
    b_html = board_resp.data.decode("utf-8")
    assert b_html.count(f'data-bs-target="#boardChecklistModal-{task.id}"') == 1

    idx_banana = b_html.index("Banana Todo")
    idx_mango = b_html.index("Mango Todo")
    idx_alpha = b_html.index("Alpha Completed")
    idx_zebra = b_html.index("Zebra Completed")
    assert idx_banana < idx_mango < idx_alpha < idx_zebra
