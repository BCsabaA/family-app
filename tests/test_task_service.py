"""Unit tests for v2.2.0 Task & Tag Service Layer."""
from datetime import date, timedelta
import pytest
from app.extensions import db
from app.models.task import TaskItem
from app.models.user import User
from app.services.task_service import (
    TaskServiceError,
    add_subtask,
    calculate_next_due_date,
    create_project,
    create_task,
    delete_subtask,
    get_or_create_global_tag,
    get_project_progress,
    set_task_status,
    spawn_due_recurring_tasks,
    toggle_subtask,
)


@pytest.fixture
def task_user(app):
    """Create a test user for task operations."""
    u = User(username="task_hero", display_name="Task Hero", is_admin=False)
    u.set_password("pass123")
    db.session.add(u)
    db.session.commit()
    return u


def test_global_tags_idempotent_and_inline_resolution(task_user):
    """Verify global tags can be created idempotently and resolved inline during task creation."""
    t1 = get_or_create_global_tag("Home Renovation", color_code="#ff5733")
    t2 = get_or_create_global_tag("home-renovation")
    assert t1.id == t2.id

    task = create_task(
        title="Paint ceiling",
        tag_ids=[t1.id],
        inline_tag_names="Urgent, Painting, Urgent",
        estimated_minutes=120,
    )
    tag_slugs = {t.slug for t in task.tags}
    assert tag_slugs == {"home-renovation", "urgent", "painting"}


def test_project_progress_and_remaining_minutes(task_user):
    """Verify project completion percentage and remaining estimated minutes calculation."""
    proj = create_project(
        code="RENO",
        name="Bathroom Renovation",
        owner_id=task_user.id,
        inline_tag_names="House",
    )

    t1 = create_task(title="Buy tiles", project_id=proj.id, estimated_minutes=60)
    t2 = create_task(title="Install sink", project_id=proj.id, estimated_minutes=90)

    set_task_status(t1.id, "DONE")

    stats = get_project_progress(proj.id)
    assert stats["total_tasks"] == 2
    assert stats["done_tasks"] == 1
    assert stats["open_tasks"] == 1
    assert stats["percent"] == 50
    assert stats["remaining_minutes"] == 90


def test_subtask_checklist_lifecycle(task_user):
    """Verify creating, toggling, and deleting checklist subtasks."""
    task = create_task(
        title="Pack for vacation",
        subtask_titles=["Passports", "Chargers"],
    )
    assert len(task.subtasks) == 2

    sub3 = add_subtask(task.id, "First-aid kit")
    assert sub3.is_completed is False

    toggled = toggle_subtask(sub3.id)
    assert toggled.is_completed is True

    delete_subtask(sub3.id)
    db.session.refresh(task)
    assert len(task.subtasks) == 2


def test_recurring_task_spawns_on_completion_with_reset_subtasks(task_user):
    """Verify completing a recurring task spawns the next occurrence with fresh subtasks and tags."""
    due = date(2026, 11, 10)
    task = create_task(
        title="Take out recycling",
        due_date=due,
        estimated_minutes=15,
        recurrence_rule="WEEKLY",
        recurrence_interval=1,
        inline_tag_names="Chores",
        subtask_titles=["Plastic", "Paper"],
    )
    toggle_subtask(task.subtasks[0].id)

    completed_task, next_task = set_task_status(task.id, "DONE")
    assert completed_task.status == "DONE"
    assert completed_task.completed_at is not None

    assert next_task is not None
    assert next_task.status == "TODO"
    assert next_task.due_date == date(2026, 11, 17)
    assert next_task.estimated_minutes == 15
    assert len(next_task.tags) == 1
    assert len(next_task.subtasks) == 2
    assert all(not s.is_completed for s in next_task.subtasks)


def test_overdue_incomplete_recurring_tasks_pile_up(task_user):
    """Verify overdue unfinished recurring tasks automatically spawn subsequent due instances."""
    today = date.today()
    two_days_ago = today - timedelta(days=2)

    overdue_task = create_task(
        title="Daily boiler check",
        due_date=two_days_ago,
        recurrence_rule="DAILY",
        recurrence_interval=1,
    )

    spawned = spawn_due_recurring_tasks(reference_date=today)
    assert len(spawned) == 2

    all_instances = db.session.scalars(
        db.select(TaskItem)
        .filter_by(title="Daily boiler check")
        .order_by(TaskItem.due_date.asc())
    ).all()
    assert len(all_instances) == 3
    assert [t.due_date for t in all_instances] == [
        two_days_ago,
        today - timedelta(days=1),
        today,
    ]
    assert all(t.status == "TODO" for t in all_instances)

    # Second run on the same day should be idempotent (spawn 0 duplicates)
    spawned_again = spawn_due_recurring_tasks(reference_date=today)
    assert len(spawned_again) == 0


def test_monthly_and_yearly_date_math():
    """Verify end-of-month clamping for monthly and yearly recurrence."""
    jan_31 = date(2026, 1, 31)
    assert calculate_next_due_date(jan_31, "MONTHLY", 1) == date(2026, 2, 28)

    leap_day = date(2024, 2, 29)
    assert calculate_next_due_date(leap_day, "YEARLY", 1) == date(2025, 2, 28)

    with pytest.raises(TaskServiceError):
        calculate_next_due_date(jan_31, "HOURLY", 1)

