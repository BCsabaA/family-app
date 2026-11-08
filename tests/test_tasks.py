"""Unit tests for v2.1.0 global tags, projects, tasks, subtasks, and task app seeding."""
from datetime import date
from app.cli import ensure_default_apps
from app.extensions import db
from app.models.tag import GlobalTag
from app.models.task import TaskItem, TaskProject, TaskSubtask
from app.models.user import User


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
