"""Unit tests for v2.1.0 global tags, projects, tasks, subtasks, and task app seeding."""
from datetime import date
#from flask_login import current_user
from app.cli import ensure_default_apps, ensure_currencies_and_countries
from app.extensions import db
from app.models.tag import GlobalTag
from app.models.task import TaskItem, TaskProject, TaskSubtask
from app.models.user import User
from app.services.task_service import calculate_next_due_date, create_task


def test_tasks_app_and_global_tags_seeded(app):
    """Verify tasks app icon is seeded and global tags can be created."""
    ensure_default_apps()
    
    tag = GlobalTag(name="Renovation", slug="renovation", color_code="#ffc107")
    db.session.add(tag)
    db.session.commit()

    saved_tag = db.session.scalar(db.select(GlobalTag).filter_by(slug="renovation"))
    assert saved_tag is not None
    assert saved_tag.name == "Renovation"


def test_project_task_and_subtask_hierarchy(app):
    """Verify projects, tasks with estimated time/recurrence, and subtask checklists."""
    user = User(username="boss", display_name="Boss", is_admin=True)
    user.set_password("pass123")
    db.session.add(user)
    db.session.commit()

    project = TaskProject(code="HOME", name="Home Improvement", owner_id=user.id)
    db.session.add(project)
    db.session.commit()

    task = TaskItem(
        project_id=project.id,
        title="Fix kitchen sink",
        description="Leaking pipe under the sink",
        priority="HIGH",
        creator_id=user.id,
        assignee_id=user.id,
        estimated_minutes=45,
        recurrence_rule="WEEKLY",
        recurrence_interval=2,
    )
    db.session.add(task)
    db.session.commit()

    sub1 = TaskSubtask(task_id=task.id, title="Buy wrench", is_completed=True)
    sub2 = TaskSubtask(task_id=task.id, title="Tighten nut", is_completed=False)
    db.session.add_all([sub1, sub2])
    db.session.commit()

    fetched_task = db.session.get(TaskItem, task.id)
    assert fetched_task.project.name == "Home Improvement"
    assert fetched_task.estimated_minutes == 45
    assert fetched_task.recurrence_rule == "WEEKLY"
    assert len(fetched_task.subtasks) == 2
    assert fetched_task.subtasks[0].is_completed is True

def test_tasks_blueprint_projects_and_tags_routes(client, app):
    """Verify /tasks dashboard, project creation with inline tags, and global tag management."""
    ensure_default_apps()

    admin = User(username="task_admin", display_name="Task Admin", is_admin=True)
    admin.set_password("pass123")
    outsider = User(username="task_outsider", display_name="Outsider", is_admin=False)
    outsider.set_password("pass123")
    db.session.add_all([admin, outsider])
    db.session.commit()

    # 1. User with NONE permission gets 403
    client.post("/login", data={"username": "task_outsider", "password": "pass123"})
    assert client.get("/tasks").status_code == 403
    client.post("/logout")

    # 2. Admin can access /tasks and create projects + inline tags
    client.post("/login", data={"username": "task_admin", "password": "pass123"})
    resp = client.get("/tasks")
    assert resp.status_code == 200
    assert b"Task Manager" in resp.data

    create_proj_resp = client.post(
        "/tasks/projects/add",
        data={
            "code": "yard",
            "name": "Backyard Makeover",
            "description": "Garden and patio tasks",
            "color_code": "#198754",
            "icon_class": "bi-tree",
            "owner_id": str(admin.id),
            "due_date": "2027-06-15",
            "inline_tags": "Garden, Outdoor",
        },
        follow_redirects=True,
    )
    assert create_proj_resp.status_code == 200
    assert b"Backyard Makeover" in create_proj_resp.data
    assert b"#garden" in create_proj_resp.data
    assert b"#outdoor" in create_proj_resp.data

    # 3. Create a global tag directly via /tasks/tags/add
    tag_resp = client.post(
        "/tasks/tags/add",
        data={
            "name": "Family Priority",
            "color_code": "#dc3545",
            "icon_class": "bi-star-fill",
        },
        follow_redirects=True,
    )
    assert tag_resp.status_code == 200
    assert b"#family-priority" in tag_resp.data

def test_task_workspace_crud_checklist_and_recurrence_routes(client, app):
    """Verify /tasks/list task creation (with hours->minutes conversion), checklist routes, and DONE recurrence."""
    ensure_default_apps()

    admin = User(username="work_admin", display_name="Work Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "work_admin", "password": "pass123"})

    # 1. Create a recurring task with 2 hours estimated time and 2 checklist lines
    create_resp = client.post(
        "/tasks/items/add",
        data={
            "title": "Clean gutters",
            "priority": "HIGH",
            "assignee_id": str(admin.id),
            "due_date": date.today().isoformat(),
            "estimated_value": "2",
            "estimated_unit": "hours",
            "recurrence_rule": "MONTHLY",
            "recurrence_interval": "1",
            "inline_tags": "Roof, Autumn",
            "subtasks_text": "Get ladder\nClear leaves",
        },
        follow_redirects=True,
    )
    assert create_resp.status_code == 200
    assert b"Clean gutters" in create_resp.data
    assert b"#Roof" in create_resp.data

    task = db.session.scalar(db.select(TaskItem).filter_by(title="Clean gutters"))
    assert task is not None
    assert task.estimated_minutes == 120
    assert len(task.subtasks) == 2

    # 2. Add a 3rd checklist item and toggle it via route
    client.post(
        f"/tasks/items/{task.id}/subtasks/add",
        data={"title": "Flush downspout"},
        follow_redirects=True,
    )
    db.session.refresh(task)
    assert len(task.subtasks) == 3

    sub_to_toggle = task.subtasks[0]
    client.post(f"/tasks/subtasks/{sub_to_toggle.id}/toggle", follow_redirects=True)
    db.session.refresh(sub_to_toggle)
    assert sub_to_toggle.is_completed is True

    # 3. Mark recurring task DONE via route -> should spawn next month's instance (2026-12-10)
    status_resp = client.post(
        f"/tasks/items/{task.id}/status",
        data={"status": "DONE"},
        follow_redirects=True,
    )
    expected_next_str = calculate_next_due_date(date.today(), "MONTHLY", 1).isoformat()
    assert status_resp.status_code == 200
    assert f"Next recurring instance scheduled for {expected_next_str}".encode() in status_resp.data

    all_gutter_tasks = db.session.scalars(
        db.select(TaskItem).filter_by(title="Clean gutters").order_by(TaskItem.due_date.asc())
    ).all()
    assert len(all_gutter_tasks) == 2
    assert all_gutter_tasks[0].status == "DONE"
    assert all_gutter_tasks[1].status == "TODO"
    assert all_gutter_tasks[1].due_date.isoformat() == expected_next_str

def test_kanban_board_combined_filters_and_deadline_alerts(client, app):
    """Verify v3.0.0 Kanban board, combined global tag/assignee filtering, and overdue/due-today alerts."""
    from datetime import timedelta
    from app.services.task_service import create_task, get_task_deadline_alerts

    ensure_default_apps()

    u1 = User(username="kanban_u1", display_name="Kanban One", is_admin=True)
    u1.set_password("pass123")
    u2 = User(username="kanban_u2", display_name="Kanban Two", is_admin=True)
    u2.set_password("pass123")
    db.session.add_all([u1, u2])
    db.session.commit()

    today = date.today()
    yesterday = today - timedelta(days=1)

    t_overdue = create_task(
        title="Fix broken fence",
        priority="CRITICAL",
        assignee_id=u1.id,
        due_date=yesterday,
        estimated_minutes=90,
        inline_tag_names="Urgent, Exterior",
    )
    t_today = create_task(
        title="Pay water bill",
        priority="HIGH",
        assignee_id=u2.id,
        due_date=today,
        estimated_minutes=15,
        inline_tag_names="Finance",
    )

    # 1. Verify deadline alert service
    alerts_all = get_task_deadline_alerts(reference_date=today)
    assert len(alerts_all["overdue"]) == 1
    assert alerts_all["overdue"][0].id == t_overdue.id
    assert len(alerts_all["due_today"]) == 1
    assert alerts_all["due_today"][0].id == t_today.id

    # 2. Verify Kanban board route and tag filtering
    client.post("/login", data={"username": "kanban_u1", "password": "pass123"})

    board_resp = client.get("/tasks/board")
    assert board_resp.status_code == 200
    assert b"Kanban Board" in board_resp.data
    assert b"Overdue Tasks" in board_resp.data
    assert b"Due Today" in board_resp.data
    assert b"Fix broken fence" in board_resp.data
    assert b"Pay water bill" in board_resp.data

    # Filter Kanban board by #exterior tag -> only 'Fix broken fence' should appear in cards
    exterior_tag = db.session.scalar(db.select(GlobalTag).filter_by(slug="exterior"))
    filtered_resp = client.get(f"/tasks/board?tag_id={exterior_tag.id}&assignee_id={u1.id}")
    assert filtered_resp.status_code == 200
    assert b"Fix broken fence" in filtered_resp.data

def test_quick_task_capture_with_defaults(client, app):
    """Verify v5.10.0 quick task capture using default project and pending preference."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="quick_task_admin", display_name="Quick Task Admin", is_admin=True)
    admin.set_password("pass123")
    
    project = TaskProject(code="QUICK", name="Quick Project")
    db.session.add_all([admin, project])
    db.session.commit()

    # Set user preferences
    admin.default_project_id = project.id
    admin.quick_task_pending = True
    db.session.commit()

    client.post("/login", data={"username": "quick_task_admin", "password": "pass123"})

    # Submit quick task
    resp = client.post(
        "/tasks/quick-add",
        data={
            "title": "Buy milk from quick capture",
            "project_id": "",  # should fallback to default project
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200

    # Verify task was created in default project with Pending Review tag
    task = db.session.scalar(db.select(TaskItem).filter_by(title="Buy milk from quick capture"))
    assert task is not None
    assert task.project_id == project.id
    assert any(tag.name == "Pending Review" for tag in task.tags)

def test_accented_tags_visual_icon_picker_and_random_color_ui(client, app):
    """Verify v5.15.0 accented tag names (#ajándék), transliterated slugs, visual icon picker, and random color button."""
    ensure_default_apps()
    admin = User(username="tag_ui_admin", display_name="Tag UI Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "tag_ui_admin", "password": "pass123"})

    # 1. Create a tag with Hungarian accented characters
    resp = client.post(
        "/tasks/tags/add",
        data={
            "name": "ajándék",
            "color_code": "#d63384",
            "icon_class": "bi-gift-fill",
            "description": "Családi ajándékok",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    tag = db.session.scalar(db.select(GlobalTag).filter_by(name="ajándék"))
    assert tag is not None
    assert tag.slug == "ajandek"  # Accents transliterated instead of stripped to 'ajndk'

    # 2. Verify Tasks index renders visual icon picker, random color button, and accented tag name
    idx_resp = client.get("/tasks/")
    assert idx_resp.status_code == 200
    assert "ajándék".encode("utf-8") in idx_resp.data
    assert b"selectIconPicker(" in idx_resp.data
    assert b"randomizeColorInput(" in idx_resp.data

    # 3. Verify Task Workspace renders '#ajándék' on tag badges
    list_resp = client.get("/tasks/list")
    assert list_resp.status_code == 200
    assert "#ajándék".encode("utf-8") in list_resp.data

def test_full_spectrum_random_color_and_persistent_checklist_modal(client, app):
    """Verify v6.0.0 full-spectrum random hex generator and persistent checklist modal across edits."""
    ensure_default_apps()
    admin = User(username="v600_admin", display_name="V600 Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "v600_admin", "password": "pass123"})

    # 1. Verify full-spectrum random color generator (16777216 colors, no fixed palette)
    idx_resp = client.get("/tasks/")
    assert idx_resp.status_code == 200
    assert b"16777216" in idx_resp.data

    # 2. Create a task and verify subtask add/toggle/delete redirect with open_checklist=<task.id>
    task = create_task(title="Multi-edit Checklist Task")

    add_resp = client.post(
        f"/tasks/items/{task.id}/subtasks/add",
        data={"title": "Step 1", "next": "/tasks/list"},
        follow_redirects=False,
    )
    assert add_resp.status_code == 302
    assert f"open_checklist={task.id}" in add_resp.headers["Location"]

    sub = task.subtasks[0]
    toggle_resp = client.post(
        f"/tasks/subtasks/{sub.id}/toggle",
        data={"next": "/tasks/board"},
        follow_redirects=False,
    )
    assert toggle_resp.status_code == 302
    assert f"open_checklist={task.id}" in toggle_resp.headers["Location"]

    del_resp = client.post(
        f"/tasks/subtasks/{sub.id}/delete",
        data={"next": "/tasks/list"},
        follow_redirects=False,
    )
    assert del_resp.status_code == 302
    assert f"open_checklist={task.id}" in del_resp.headers["Location"]

    # Verify Done / Close button and auto-reopen script exist in list and board templates
    list_page = client.get(f"/tasks/list?open_checklist={task.id}")
    assert list_page.status_code == 200
    assert b"Done / Close" in list_page.data
    assert b"open_checklist" in list_page.data

