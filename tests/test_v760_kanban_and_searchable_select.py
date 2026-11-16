"""Integration tests for v7.6.0 Kanban UX improvements and reusable Searchable Select with inline '+' quick creation."""
from datetime import date, timedelta
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.application import Application
from app.models.finance import Wallet
from app.models.shopping import ShoppingList
from app.models.task import TaskItem, TaskProject
from app.models.user import User


def test_v760_kanban_landing_clickable_alerts_card_edit_and_context_return(client, app):
    """Verify Task Manager opens Kanban board, overdue/today badges open edit modals, and editing returns to filtered URL."""
    ensure_default_apps()
    admin = User(username="v76_admin", display_name="v7.6 Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    # Verify Task Manager default app target_url is /tasks/board
    task_app = db.session.scalar(db.select(Application).filter_by(slug="tasks"))
    assert task_app is not None
    assert task_app.target_url == "/tasks/board"

    today = date.today()
    yesterday = today - timedelta(days=1)

    overdue_task = TaskItem(
        title="Fix Roof Leak",
        priority="HIGH",
        status="TODO",
        due_date=yesterday,
        creator_id=admin.id,
        assignee_id=admin.id,
    )
    today_task = TaskItem(
        title="Pay Water Bill",
        priority="MEDIUM",
        status="TODO",
        due_date=today,
        creator_id=admin.id,
        assignee_id=admin.id,
    )
    db.session.add_all([overdue_task, today_task])
    db.session.commit()

    client.post("/login", data={"username": "v76_admin", "password": "pass123"})

    # 1. Verify Kanban board renders clickable Overdue/Due Today badges and per-card Edit modal triggers
    board_resp = client.get("/tasks/board?priority=HIGH")
    assert board_resp.status_code == 200
    assert f'data-bs-target="#editBoardTaskModal-{overdue_task.id}"'.encode() in board_resp.data
    assert f'data-bs-target="#editBoardTaskModal-{today_task.id}"'.encode() in board_resp.data

    # 2. Verify editing a task preserves the exact originating URL + filter query string via 'next'
    edit_resp = client.post(
        f"/tasks/items/{overdue_task.id}/edit",
        data={
            "title": "Fix Roof Leak Immediately",
            "priority": "CRITICAL",
            "status": "IN_PROGRESS",
            "due_date": today.isoformat(),
            "next": "/tasks/board?priority=CRITICAL",
        },
        follow_redirects=False,
    )
    assert edit_resp.status_code == 302
    assert edit_resp.headers["Location"].endswith("/tasks/board?priority=CRITICAL")

    db.session.refresh(overdue_task)
    assert overdue_task.title == "Fix Roof Leak Immediately"
    assert overdue_task.status == "IN_PROGRESS"


def test_v760_searchable_select_and_inline_quick_create_on_desktop(client, app):
    """Verify Searchable Select widgets render on Desktop QCC and '+' quick-create API creates Project, Wallet, and ShoppingList."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="qcc_ss_admin", display_name="QCC SS Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "qcc_ss_admin", "password": "pass123"})

    # 1. Verify Desktop renders the 4 Searchable Select widgets in Quick Command Center
    desk_resp = client.get("/")
    assert desk_resp.status_code == 200
    assert b"qcc_task_project_container" in desk_resp.data
    assert b"qcc_expense_wallet_container" in desk_resp.data
    assert b"qcc_shopping_list_container" in desk_resp.data
    assert b"qcc_note_project_container" in desk_resp.data

    # 2. Test inline '+' quick-create for a new Project
    p_resp = client.post(
        "/master-data/quick-create",
        json={"entity_type": "project", "name": "Garage Solar"},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert p_resp.status_code == 200
    p_data = p_resp.get_json()
    assert p_data["status"] == "ok"
    created_proj = db.session.get(TaskProject, p_data["id"])
    assert created_proj is not None
    assert created_proj.name == "Garage Solar"

    # 3. Test inline '+' quick-create for a new Wallet
    w_resp = client.post(
        "/master-data/quick-create",
        json={"entity_type": "wallet", "name": "Holiday Euro Pocket"},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert w_resp.status_code == 200
    w_data = w_resp.get_json()
    assert w_data["status"] == "ok"
    created_wallet = db.session.get(Wallet, w_data["id"])
    assert created_wallet is not None
    assert created_wallet.name == "Holiday Euro Pocket"

    # 4. Test inline '+' quick-create for a new Shopping List
    sl_resp = client.post(
        "/master-data/quick-create",
        json={"entity_type": "shopping_list", "name": "Weekend BBQ List"},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert sl_resp.status_code == 200
    sl_data = sl_resp.get_json()
    assert sl_data["status"] == "ok"
    created_slist = db.session.get(ShoppingList, sl_data["id"])
    assert created_slist is not None
    assert created_slist.name == "Weekend BBQ List"
