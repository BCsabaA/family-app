"""Integration tests for v9.0.0 Major Release: Checklist top bar & focus rules, None-category item filtering, Inbox uncategorized items, and Collapsible Filter Panels."""
from app.cli import ensure_currencies_and_countries, ensure_default_apps, ensure_default_units
from app.extensions import db
from app.models.inventory import InventoryCategory, InventoryItem, InventoryUnit
from app.models.task import TaskItem, TaskSubtask
from app.models.user import User


def test_v900_checklist_ux_uncategorized_filters_inbox_and_collapsible_filter_bars(client, app):
    """Verify all 4 v9.0.0 enhancements across Tasks, Catalog Items, Evening Review Inbox, and Filter Panels."""
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="v900_admin", display_name="v9.0 Admin", is_admin=True)
    admin.set_password("pass123")

    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))
    cat_dairy = InventoryCategory(name="Dairy", color_code="#0dcaf0", is_active=True)
    db.session.add_all([admin, cat_dairy])
    db.session.flush()

    item_categorized = InventoryItem(
        name="Greek Yogurt",
        unit_id=unit_pcs.id,
        category_id=cat_dairy.id,
        is_stocked=True,
        is_active=True,
    )
    item_uncategorized = InventoryItem(
        name="Mystery Spice Mix",
        unit_id=unit_pcs.id,
        category_id=None,
        is_stocked=False,
        is_active=True,
    )
    task = TaskItem(
        title="Prepare v9.0 Release",
        priority="HIGH",
        status="TODO",
        creator_id=admin.id,
        assignee_id=admin.id,
    )
    db.session.add_all([item_categorized, item_uncategorized, task])
    db.session.commit()

    client.post("/login", data={"username": "v900_admin", "password": "pass123"})

    # 1. Checklist UX: Add form is at the top of the modal; adding focuses input, toggling/deleting does NOT focus
    add_sub_resp = client.post(
        f"/tasks/items/{task.id}/subtasks/add",
        data={"title": "Step One", "next": "/tasks/board"},
        follow_redirects=False,
    )
    assert add_sub_resp.status_code in (302, 303)
    assert f"open_checklist={task.id}" in add_sub_resp.location
    assert "focus_checklist=1" in add_sub_resp.location

    sub = db.session.scalar(db.select(TaskSubtask).filter_by(task_id=task.id, title="Step One"))
    assert sub is not None

    # Verify add form renders ABOVE the checklist items inside the modal HTML
    board_resp = client.get("/tasks/board")
    b_html = board_resp.data.decode("utf-8")
    modal_html = b_html[b_html.index(f'id="boardChecklistModal-{task.id}"'):]
    assert modal_html.index(f"/tasks/items/{task.id}/subtasks/add") < modal_html.index("Step One")

    # Toggling subtask keeps modal open WITHOUT focus_checklist=1
    toggle_resp = client.post(
        f"/tasks/subtasks/{sub.id}/toggle",
        data={"next": "/tasks/board"},
        follow_redirects=False,
    )
    assert toggle_resp.status_code in (302, 303)
    assert f"open_checklist={task.id}" in toggle_resp.location
    assert "focus_checklist=1" not in toggle_resp.location

    # Deleting subtask keeps modal open WITHOUT focus_checklist=1
    del_resp = client.post(
        f"/tasks/subtasks/{sub.id}/delete",
        data={"next": "/tasks/board"},
        follow_redirects=False,
    )
    assert del_resp.status_code in (302, 303)
    assert f"open_checklist={task.id}" in del_resp.location
    assert "focus_checklist=1" not in del_resp.location

    # 2. Filter Catalog Items by category_id=none on /master-data/items and /shopping/catalog
    md_none_resp = client.get("/master-data/items?category_id=none")
    assert md_none_resp.status_code == 200
    assert b"Mystery Spice Mix" in md_none_resp.data
    assert b"Greek Yogurt" not in md_none_resp.data

    cat_none_resp = client.get("/shopping/catalog?category_id=none")
    assert cat_none_resp.status_code == 200
    assert b"Mystery Spice Mix" in cat_none_resp.data
    assert b"Greek Yogurt" not in cat_none_resp.data

    # 3. Evening Review (/inbox): Uncategorized active items appear and can be categorized inline
    inbox_resp = client.get("/inbox")
    assert inbox_resp.status_code == 200
    assert b"4. Uncategorized Active Catalog Items" in inbox_resp.data
    assert b"Mystery Spice Mix" in inbox_resp.data

    cat_assign_resp = client.post(
        f"/inbox/items/{item_uncategorized.id}/categorize",
        data={"category_id": str(cat_dairy.id), "is_stocked": "1"},
        follow_redirects=True,
    )
    assert cat_assign_resp.status_code == 200
    db.session.refresh(item_uncategorized)
    assert item_uncategorized.category_id == cat_dairy.id
    assert item_uncategorized.is_stocked is True

    # 4. Collapsible Filter Panel script with active/total counter is present globally
    assert b"filter-panel-toggle-btn" in md_none_resp.data
    assert b"collapsibleFilterPanel_" in md_none_resp.data
