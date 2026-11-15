"""Business logic and service layer for Global Tags and Task Manager (v2.2.0)."""
import calendar
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from flask_login import current_user
from sqlalchemy import func
from app.extensions import db
from app.models.tag import GlobalTag
from app.models.task import TaskItem, TaskProject, TaskSubtask

VALID_PROJECT_STATUSES = {"PLANNED", "ACTIVE", "ON_HOLD", "COMPLETED", "ARCHIVED"}
VALID_TASK_STATUSES = {"TODO", "IN_PROGRESS", "BLOCKED", "DONE", "CANCELLED"}
VALID_PRIORITIES = {"LOW", "MEDIUM", "HIGH", "CRITICAL"}
VALID_RECURRENCE_RULES = {"NONE", "DAILY", "WEEKLY", "MONTHLY", "YEARLY"}

SLUG_REGEX = re.compile(r"[^a-z0-9-]+")


class TaskServiceError(Exception):
    """Custom exception raised for invalid task, project, or tag operations."""


def _get_current_user_id() -> int | None:
    """Safely return current authenticated user ID or None."""
    if current_user and current_user.is_authenticated:
        return current_user.id
    return None


def slugify_tag(raw_name: str) -> str:
    """Convert a tag name (including accented characters) into a clean lowercase URL-safe slug."""
    normalized = unicodedata.normalize("NFKD", raw_name.strip())
    ascii_text = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    cleaned = ascii_text.lower().replace("_", "-").replace(" ", "-")
    return SLUG_REGEX.sub("", cleaned).strip("-")


def get_or_create_global_tag(
    name: str,
    color_code: str = "#0dcaf0",
    icon_class: str = "bi-tag-fill",
    description: str | None = None,
    commit: bool = True,
) -> GlobalTag:
    """Retrieve an existing GlobalTag by slug/name or create a new one idempotently."""
    clean_name = name.strip()
    slug = slugify_tag(clean_name)
    if not clean_name or not slug:
        raise TaskServiceError("Tag name cannot be empty.")

    existing = db.session.scalar(
        db.select(GlobalTag).filter(
            (GlobalTag.slug == slug) | (func.lower(GlobalTag.name) == clean_name.lower())
        )
    )
    if existing:
        return existing

    tag = GlobalTag(
        name=clean_name[:64],
        slug=slug[:64],
        color_code=(color_code or "#0dcaf0").strip()[:32],
        icon_class=(icon_class or "bi-tag-fill").strip()[:64],
        description=description.strip()[:255] if description else None,
        is_active=True, created_by_id=_get_current_user_id(),
    )
    db.session.add(tag)
    if commit:
        db.session.commit()
    else:
        db.session.flush()
    return tag


def resolve_tags(
    tag_ids: list[int] | None = None,
    inline_tag_names: str | list[str] | None = None,
) -> list[GlobalTag]:
    """Resolve both existing tag IDs and newly typed inline tag names into GlobalTag objects."""
    resolved: dict[int, GlobalTag] = {}

    if tag_ids:
        for tid in tag_ids:
            tag_obj = db.session.get(GlobalTag, int(tid))
            if tag_obj and tag_obj.is_active:
                resolved[tag_obj.id] = tag_obj

    if inline_tag_names:
        if isinstance(inline_tag_names, str):
            raw_list = [part.strip() for part in inline_tag_names.split(",") if part.strip()]
        else:
            raw_list = [str(part).strip() for part in inline_tag_names if str(part).strip()]

        for raw_name in raw_list:
            tag_obj = get_or_create_global_tag(raw_name, commit=False)
            resolved[tag_obj.id] = tag_obj

    return list(resolved.values())


def calculate_next_due_date(base_date: date, rule: str, interval: int = 1) -> date:
    """Calculate the next occurrence date based on recurrence rule and interval."""
    rule_upper = (rule or "NONE").strip().upper()
    step = max(1, int(interval or 1))

    if rule_upper == "DAILY":
        return base_date + timedelta(days=step)
    if rule_upper == "WEEKLY":
        return base_date + timedelta(weeks=step)
    if rule_upper == "MONTHLY":
        month_index = base_date.month - 1 + step
        year = base_date.year + month_index // 12
        month = month_index % 12 + 1
        max_day = calendar.monthrange(year, month)[1]
        return date(year, month, min(base_date.day, max_day))
    if rule_upper == "YEARLY":
        year = base_date.year + step
        max_day = calendar.monthrange(year, base_date.month)[1]
        return date(year, base_date.month, min(base_date.day, max_day))

    raise TaskServiceError(f"Unsupported recurrence rule: {rule}")


def create_project(
    code: str,
    name: str,
    description: str | None = None,
    color_code: str = "#0d6efd",
    icon_class: str = "bi-kanban",
    owner_id: int | None = None,
    due_date: date | None = None,
    tag_ids: list[int] | None = None,
    inline_tag_names: str | list[str] | None = None,
) -> TaskProject:
    """Create a new task project with optional global tags."""
    clean_code = code.strip().upper()
    clean_name = name.strip()
    if not clean_code or not clean_name:
        raise TaskServiceError("Project code and name are required.")

    existing = db.session.scalar(
        db.select(TaskProject).filter(
            (func.upper(TaskProject.code) == clean_code)
            | (func.lower(TaskProject.name) == clean_name.lower())
        )
    )
    if existing:
        raise TaskServiceError("A project with this code or name already exists.")

    project = TaskProject(
        code=clean_code[:16],
        name=clean_name[:120],
        description=description.strip()[:500] if description else None,
        status="ACTIVE",
        color_code=(color_code or "#0d6efd").strip()[:32],
        icon_class=(icon_class or "bi-kanban").strip()[:64],
        owner_id=owner_id if owner_id is not None else _get_current_user_id(),
        due_date=due_date, is_active=True, created_by_id=_get_current_user_id(),
    )
    project.tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tag_names)
    db.session.add(project)
    db.session.commit()
    return project


def get_project_progress(project_id: int) -> dict:
    """Return completion statistics and remaining estimated time for a project."""
    project = db.session.get(TaskProject, project_id)
    if not project:
        raise TaskServiceError("Project not found.")

    active_tasks = [t for t in project.tasks if t.status != "CANCELLED"]
    total = len(active_tasks)
    done = sum(1 for t in active_tasks if t.status == "DONE")
    percent = int(round((done / total) * 100)) if total > 0 else 0
    remaining_minutes = sum(
        (t.estimated_minutes or 0) for t in active_tasks if t.status != "DONE"
    )

    return {
        "project": project,
        "total_tasks": total,
        "done_tasks": done,
        "open_tasks": total - done,
        "percent": percent,
        "remaining_minutes": remaining_minutes,
    }


def create_task(
    title: str,
    project_id: int | None = None,
    description: str | None = None,
    priority: str = "MEDIUM",
    assignee_id: int | None = None,
    due_date: date | None = None,
    estimated_minutes: int | None = None,
    recurrence_rule: str | None = None,
    recurrence_interval: int = 1,
    tag_ids: list[int] | None = None,
    inline_tag_names: str | list[str] | None = None,
    subtask_titles: list[str] | None = None,
) -> TaskItem:
    """Create a new task with optional global tags, recurrence, and checklist subtasks."""
    clean_title = title.strip()
    if not clean_title:
        raise TaskServiceError("Task title is required.")

    prio = (priority or "MEDIUM").strip().upper()
    if prio not in VALID_PRIORITIES:
        raise TaskServiceError(f"Invalid priority '{priority}'.")

    rule = (recurrence_rule or "NONE").strip().upper()
    if rule not in VALID_RECURRENCE_RULES:
        raise TaskServiceError(f"Invalid recurrence rule '{recurrence_rule}'.")
    stored_rule = None if rule == "NONE" else rule

    interval = max(1, int(recurrence_interval or 1))

    if estimated_minutes is not None and int(estimated_minutes) <= 0:
        raise TaskServiceError("Estimated time must be greater than zero minutes.")

    effective_due_date = due_date
    if stored_rule and effective_due_date is None:
        effective_due_date = date.today()

    task = TaskItem(
        project_id=project_id,
        title=clean_title[:200],
        description=description.strip() if description else None,
        status="TODO",
        priority=prio,
        creator_id=_get_current_user_id(),
        assignee_id=assignee_id,
        due_date=effective_due_date,
        estimated_minutes=int(estimated_minutes) if estimated_minutes is not None else None,
        recurrence_rule=stored_rule,
        recurrence_interval=interval,
    )
    task.tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tag_names)
    db.session.add(task)
    db.session.flush()

    if subtask_titles:
        for idx, raw_sub in enumerate(subtask_titles, start=1):
            sub_clean = str(raw_sub).strip()
            if sub_clean:
                db.session.add(
                    TaskSubtask(
                        task_id=task.id,
                        title=sub_clean[:255],
                        is_completed=False,
                        sort_order=idx * 10,
                    )
                )

    db.session.commit()
    return task


def _clone_recurring_instance(source_task: TaskItem, next_due: date) -> TaskItem | None:
    """Create the next recurring task instance if one does not already exist for next_due."""
    existing = db.session.scalar(
        db.select(TaskItem).filter_by(
            project_id=source_task.project_id,
            title=source_task.title,
            recurrence_rule=source_task.recurrence_rule,
            due_date=next_due,
        )
    )
    if existing:
        return None

    new_task = TaskItem(
        project_id=source_task.project_id,
        title=source_task.title,
        description=source_task.description,
        status="TODO",
        priority=source_task.priority,
        creator_id=source_task.creator_id,
        assignee_id=source_task.assignee_id,
        due_date=next_due,
        estimated_minutes=source_task.estimated_minutes,
        recurrence_rule=source_task.recurrence_rule,
        recurrence_interval=source_task.recurrence_interval,
    )
    new_task.tags = list(source_task.tags)
    db.session.add(new_task)
    db.session.flush()

    for sub in sorted(source_task.subtasks, key=lambda s: s.sort_order):
        db.session.add(
            TaskSubtask(
                task_id=new_task.id,
                title=sub.title,
                is_completed=False,
                sort_order=sub.sort_order,
            )
        )
    return new_task


def set_task_status(task_id: int, new_status: str) -> tuple[TaskItem, TaskItem | None]:
    """Update a task's status and automatically spawn the next recurring task when marked DONE."""
    task = db.session.get(TaskItem, task_id)
    if not task:
        raise TaskServiceError("Task not found.")

    status_clean = new_status.strip().upper()
    if status_clean not in VALID_TASK_STATUSES:
        raise TaskServiceError(f"Invalid task status '{new_status}'.")

    previous_status = task.status
    task.status = status_clean
    spawned_task: TaskItem | None = None

    if status_clean == "DONE":
        task.completed_at = datetime.now(timezone.utc)
        if previous_status != "DONE" and task.recurrence_rule:
            base_due = task.due_date or date.today()
            next_due = calculate_next_due_date(
                base_due, task.recurrence_rule, task.recurrence_interval
            )
            spawned_task = _clone_recurring_instance(task, next_due)
    else:
        task.completed_at = None

    db.session.commit()
    return task, spawned_task


def spawn_due_recurring_tasks(reference_date: date | None = None) -> list[TaskItem]:
    """Spawn next occurrences for overdue incomplete recurring tasks so unfinished work piles up visibly."""
    ref_date = reference_date or date.today()
    overdue_recurring = db.session.scalars(
        db.select(TaskItem)
        .filter(
            TaskItem.recurrence_rule.is_not(None),
            TaskItem.status.in_(["TODO", "IN_PROGRESS", "BLOCKED"]),
            TaskItem.due_date.is_not(None),
            TaskItem.due_date < ref_date,
        )
        .order_by(TaskItem.due_date.asc())
    ).all()

    spawned: list[TaskItem] = []
    for task in overdue_recurring:
        cursor_task = task
        cursor_due = task.due_date
        safety_counter = 0
        while cursor_due < ref_date and safety_counter < 366:
            safety_counter += 1
            next_due = calculate_next_due_date(
                cursor_due, cursor_task.recurrence_rule, cursor_task.recurrence_interval
            )
            created = _clone_recurring_instance(cursor_task, next_due)
            if created is not None:
                spawned.append(created)
                cursor_task = created
            cursor_due = next_due

    if spawned:
        db.session.commit()
    return spawned


def add_subtask(task_id: int, title: str) -> TaskSubtask:
    """Append a new checklist item to an existing task."""
    task = db.session.get(TaskItem, task_id)
    if not task:
        raise TaskServiceError("Task not found.")

    clean_title = title.strip()
    if not clean_title:
        raise TaskServiceError("Subtask title cannot be empty.")

    max_order = max((s.sort_order for s in task.subtasks), default=0)
    subtask = TaskSubtask(
        task_id=task.id,
        title=clean_title[:255],
        is_completed=False,
        sort_order=max_order + 10,
    )
    db.session.add(subtask)
    db.session.commit()
    return subtask


def toggle_subtask(subtask_id: int) -> TaskSubtask:
    """Toggle completion state of a checklist item."""
    subtask = db.session.get(TaskSubtask, subtask_id)
    if not subtask:
        raise TaskServiceError("Subtask not found.")

    subtask.is_completed = not subtask.is_completed
    db.session.commit()
    return subtask


def delete_subtask(subtask_id: int) -> None:
    """Delete a checklist item."""
    subtask = db.session.get(TaskSubtask, subtask_id)
    if not subtask:
        raise TaskServiceError("Subtask not found.")

    db.session.delete(subtask)
    db.session.commit()

def convert_to_minutes(value: int | float | str | None, unit: str = "minutes") -> int | None:
    """Convert a numeric duration value (in minutes, hours, or days) into integer minutes."""
    if value is None or str(value).strip() == "":
        return None
    try:
        num = float(str(value).strip())
    except ValueError as exc:
        raise TaskServiceError("Invalid estimated duration number.") from exc

    if num <= 0:
        raise TaskServiceError("Estimated time must be greater than zero.")

    unit_clean = (unit or "minutes").strip().lower()
    if unit_clean in ("m", "min", "mins", "minute", "minutes"):
        return int(round(num))
    if unit_clean in ("h", "hr", "hrs", "hour", "hours"):
        return int(round(num * 60))
    if unit_clean in ("d", "day", "days"):
        return int(round(num * 60 * 24))

    raise TaskServiceError(f"Unsupported duration unit '{unit}'.")


def update_task(
    task_id: int,
    title: str,
    project_id: int | None = None,
    description: str | None = None,
    priority: str = "MEDIUM",
    status: str | None = None,
    assignee_id: int | None = None,
    due_date: date | None = None,
    estimated_minutes: int | None = None,
    recurrence_rule: str | None = None,
    recurrence_interval: int = 1,
    tag_ids: list[int] | None = None,
    inline_tag_names: str | list[str] | None = None,
) -> TaskItem:
    """Update an existing task's attributes, recurrence settings, and global tags."""
    task = db.session.get(TaskItem, task_id)
    if not task:
        raise TaskServiceError("Task not found.")

    clean_title = title.strip()
    if not clean_title:
        raise TaskServiceError("Task title is required.")

    prio = (priority or task.priority).strip().upper()
    if prio not in VALID_PRIORITIES:
        raise TaskServiceError(f"Invalid priority '{priority}'.")

    rule = (recurrence_rule or "NONE").strip().upper()
    if rule not in VALID_RECURRENCE_RULES:
        raise TaskServiceError(f"Invalid recurrence rule '{recurrence_rule}'.")
    stored_rule = None if rule == "NONE" else rule

    interval = max(1, int(recurrence_interval or 1))

    if estimated_minutes is not None and int(estimated_minutes) <= 0:
        raise TaskServiceError("Estimated time must be greater than zero minutes.")

    task.title = clean_title[:200]
    task.project_id = project_id
    task.description = description.strip() if description else None
    task.priority = prio
    task.assignee_id = assignee_id
    task.due_date = due_date
    task.estimated_minutes = int(estimated_minutes) if estimated_minutes is not None else None
    task.recurrence_rule = stored_rule
    task.recurrence_interval = interval
    task.tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tag_names)

    if status and status.strip().upper() != task.status:
        set_task_status(task.id, status)
    else:
        db.session.commit()

    return task

def query_filtered_tasks(
    project_id: int | None = None,
    status: str | None = None,
    priority: str | None = None,
    assignee_id: int | None = None,
    tag_id: int | None = None,
) -> list[TaskItem]:
    """Return tasks matching combined project, status, priority, assignee, and global tag filters."""
    stmt = db.select(TaskItem).order_by(
        TaskItem.due_date.asc().nullslast(),
        TaskItem.id.desc(),
    )

    if project_id is not None:
        if project_id == 0:
            stmt = stmt.filter(TaskItem.project_id.is_(None))
        else:
            stmt = stmt.filter(TaskItem.project_id == project_id)

    if status:
        status_clean = status.strip().upper()
        if status_clean in VALID_TASK_STATUSES:
            stmt = stmt.filter(TaskItem.status == status_clean)

    if priority:
        prio_clean = priority.strip().upper()
        if prio_clean in VALID_PRIORITIES:
            stmt = stmt.filter(TaskItem.priority == prio_clean)

    if assignee_id is not None:
        if assignee_id == 0:
            stmt = stmt.filter(TaskItem.assignee_id.is_(None))
        else:
            stmt = stmt.filter(TaskItem.assignee_id == assignee_id)

    if tag_id:
        stmt = stmt.filter(TaskItem.tags.any(GlobalTag.id == tag_id))

    return list(db.session.scalars(stmt).all())


def get_task_deadline_alerts(
    reference_date: date | None = None,
    assignee_id: int | None = None,
) -> dict[str, list[TaskItem]]:
    """Return overdue and due-today open tasks (TODO, IN_PROGRESS, BLOCKED)."""
    today = reference_date or date.today()
    open_statuses = ["TODO", "IN_PROGRESS", "BLOCKED"]

    base_stmt = db.select(TaskItem).filter(
        TaskItem.status.in_(open_statuses),
        TaskItem.due_date.is_not(None),
    )
    if assignee_id is not None:
        if assignee_id == 0:
            base_stmt = base_stmt.filter(TaskItem.assignee_id.is_(None))
        else:
            base_stmt = base_stmt.filter(TaskItem.assignee_id == assignee_id)

    overdue = list(
        db.session.scalars(
            base_stmt.filter(TaskItem.due_date < today).order_by(
                TaskItem.due_date.asc(), TaskItem.id.asc()
            )
        ).all()
    )
    due_today = list(
        db.session.scalars(
            base_stmt.filter(TaskItem.due_date == today).order_by(TaskItem.id.asc())
        ).all()
    )

    return {
        "overdue": overdue,
        "due_today": due_today,
    }

