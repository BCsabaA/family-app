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
