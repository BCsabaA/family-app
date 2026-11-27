"""Task Manager routes (Projects, Global Tags, Task Workspace, Kanban Board & Alerts - v3.0.0)."""
from datetime import date, datetime
from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from flask_babel import gettext as _
from app.blueprints.desktop.routes import POPULAR_ICONS
from app.blueprints.tasks import tasks_bp
from app.decorators import require_permission
from app.extensions import db
from app.models.tag import GlobalTag
from app.models.task import TaskItem, TaskProject
from app.models.user import User
from app.services.task_service import (
    VALID_PROJECT_STATUSES,
    TaskServiceError,
    add_subtask,
    convert_to_minutes,
    create_project,
    create_task,
    delete_subtask,
    get_or_create_global_tag,
    get_project_progress,
    get_task_deadline_alerts,
    query_filtered_tasks,
    resolve_tags,
    set_task_status,
    slugify_tag,
    spawn_due_recurring_tasks,
    toggle_subtask,
    update_task,
)


def _redirect_back(
    default_endpoint: str = "tasks.task_list",
    open_checklist_id: int | None = None,
    focus_checklist_input: bool = False,
):
    """Redirect to the 'next' form/query target if safe, preserving open_checklist modal state."""
    from urllib.parse import urlencode, urlparse, urlunparse, parse_qsl

    next_url = request.form.get("next") or request.args.get("next")
    target = next_url if (next_url and next_url.startswith("/")) else url_for(default_endpoint)

    if open_checklist_id is not None:
        parsed = urlparse(target)
        query_params = dict(parse_qsl(parsed.query))
        query_params["open_checklist"] = str(open_checklist_id)
        if focus_checklist_input:
            query_params["focus_checklist"] = "1"
        else:
            query_params.pop("focus_checklist", None)
        target = urlunparse(parsed._replace(query=urlencode(query_params)))

    return redirect(target)


@tasks_bp.route("", methods=["GET"])
@tasks_bp.route("/", methods=["GET"])
@require_permission("tasks", "READ")
def index():
    """Render Projects & Global Tags overview dashboard."""
    spawn_due_recurring_tasks()

    projects = db.session.scalars(
        db.select(TaskProject).order_by(
            TaskProject.status.asc(),
            TaskProject.due_date.asc().nullslast(),
            TaskProject.name.asc(),
        )
    ).all()

    project_cards = [get_project_progress(p.id) for p in projects]

    tags = db.session.scalars(
        db.select(GlobalTag).order_by(GlobalTag.name.asc())
    ).all()

    users = db.session.scalars(
        db.select(User).filter_by(active=True).order_by(User.display_name.asc())
    ).all()

    inbox_count = db.session.scalar(
        db.select(db.func.count(TaskItem.id)).filter(
            TaskItem.project_id.is_(None),
            TaskItem.status != "CANCELLED",
        )
    ) or 0

    deadline_alerts = get_task_deadline_alerts()

    return render_template(
        "tasks/index.html",
        project_cards=project_cards,
        tags=tags,
        users=users,
        inbox_count=inbox_count,
        deadline_alerts=deadline_alerts,
        popular_icons=POPULAR_ICONS,
        project_statuses=sorted(VALID_PROJECT_STATUSES),
    )


@tasks_bp.route("/projects/add", methods=["POST"])
@require_permission("tasks", "WRITE")
def add_project():
    """Create a new task project with optional existing and inline global tags."""
    try:
        code = request.form.get("code", "")
        name = request.form.get("name", "")
        description = request.form.get("description", "")
        color_code = request.form.get("color_code", "#0d6efd")
        icon_class = request.form.get("icon_class", "bi-kanban")
        owner_id = request.form.get("owner_id", type=int) or None
        due_date_str = request.form.get("due_date", "").strip()
        due_date = (
            datetime.strptime(due_date_str, "%Y-%m-%d").date() if due_date_str else None
        )
        tag_ids = request.form.getlist("tag_ids", type=int)
        inline_tags = request.form.get("inline_tags", "")

        proj = create_project(
            code=code,
            name=name,
            description=description,
            color_code=color_code,
            icon_class=icon_class,
            owner_id=owner_id,
            due_date=due_date,
            tag_ids=tag_ids,
            inline_tag_names=inline_tags,
        )
        flash(_("Project '%(name)s' (%(code)s) created successfully.", name=proj.name, code=proj.code), "success")
    except (TaskServiceError, ValueError) as exc:
        flash(_("Could not create project: %(error)s", error=exc), "danger")

    return redirect(url_for("tasks.index"))


@tasks_bp.route("/projects/<int:project_id>/edit", methods=["POST"])
@require_permission("tasks", "WRITE")
def edit_project(project_id: int):
    """Update an existing project's metadata, status, deadline, and tags."""
    project = db.session.get(TaskProject, project_id)
    if project is None:
        abort(404)

    try:
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()
        status = request.form.get("status", project.status).strip().upper()
        color_code = request.form.get("color_code", project.color_code).strip()
        icon_class = request.form.get("icon_class", project.icon_class).strip()
        owner_id = request.form.get("owner_id", type=int) or None
        due_date_str = request.form.get("due_date", "").strip()

        if not name:
            raise TaskServiceError("Project name cannot be empty.")

        if status not in VALID_PROJECT_STATUSES:
            raise TaskServiceError(f"Invalid project status '{status}'.")

        project.name = name[:120]
        project.description = description[:500] if description else None
        project.status = status
        project.color_code = (color_code or "#0d6efd")[:32]
        project.icon_class = (icon_class or "bi-kanban")[:64]
        project.owner_id = owner_id
        project.due_date = (
            datetime.strptime(due_date_str, "%Y-%m-%d").date() if due_date_str else None
        )

        tag_ids = request.form.getlist("tag_ids", type=int)
        inline_tags = request.form.get("inline_tags", "")
        project.tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tags)

        db.session.commit()
        flash(_("Updated project '%(name)s'.", name=project.name), "success")
    except (TaskServiceError, ValueError) as exc:
        db.session.rollback()
        flash(_("Could not update project: %(error)s", error=exc), "danger")

    return redirect(url_for("tasks.index"))


@tasks_bp.route("/tags/add", methods=["POST"])
@require_permission("tasks", "WRITE")
def add_global_tag():
    """Create or update a GlobalTag from the Task Manager UI."""
    try:
        name = request.form.get("name", "")
        color_code = request.form.get("color_code", "#0dcaf0")
        icon_class = request.form.get("icon_class", "bi-tag-fill")
        description = request.form.get("description", "")

        tag = get_or_create_global_tag(
            name=name,
            color_code=color_code,
            icon_class=icon_class,
            description=description,
            commit=True,
        )
        flash(_("Global tag '#%(slug)s' is ready.", slug=tag.slug), "success")
    except TaskServiceError as exc:
        flash(_("Could not create tag: %(error)s", error=exc), "danger")

    return _redirect_back("tasks.index")


@tasks_bp.route("/tags/<int:tag_id>/edit", methods=["POST"])
@require_permission("tasks", "WRITE")
def edit_global_tag(tag_id: int):
    """Edit an existing GlobalTag's display name, color, icon, or active status."""
    tag = db.session.get(GlobalTag, tag_id)
    if tag is None:
        abort(404)

    name = request.form.get("name", "").strip()
    color_code = request.form.get("color_code", tag.color_code).strip()
    icon_class = request.form.get("icon_class", tag.icon_class).strip()
    description = request.form.get("description", "").strip()
    is_active = str(request.form.get("is_active", "")).lower() in ("1", "true", "on", "yes")

    if not name or not slugify_tag(name):
        flash(_("Valid tag name is required."), "warning")
        return redirect(url_for("tasks.index"))

    tag.name = name[:64]
    tag.slug = slugify_tag(name)[:64]
    tag.color_code = (color_code or "#0dcaf0")[:32]
    tag.icon_class = (icon_class or "bi-tag-fill")[:64]
    tag.description = description[:255] if description else None
    tag.is_active = is_active

    db.session.commit()
    flash(_("Updated global tag '#%(slug)s'.", slug=tag.slug), "success")
    return redirect(url_for("tasks.index"))


# =====================================================================
# TASK WORKSPACE (LIST), KANBAN BOARD, FILTERS & DEADLINE ALERTS
# =====================================================================

@tasks_bp.route("/list", methods=["GET"])
@require_permission("tasks", "READ")
def task_list():
    """Render the interactive Task Workspace with combined filters and deadline alerts."""
    spawn_due_recurring_tasks()

    project_id = request.args.get("project_id", type=int)
    status_filter = request.args.get("status", "").strip().upper()
    priority_filter = request.args.get("priority", "").strip().upper()
    assignee_id = request.args.get("assignee_id", type=int)
    tag_id = request.args.get("tag_id", type=int)

    tasks = query_filtered_tasks(
        project_id=project_id,
        status=status_filter,
        priority=priority_filter,
        assignee_id=assignee_id,
        tag_id=tag_id,
    )
    deadline_alerts = get_task_deadline_alerts(assignee_id=assignee_id)

    projects = db.session.scalars(
        db.select(TaskProject).order_by(TaskProject.name.asc())
    ).all()
    tags = db.session.scalars(
        db.select(GlobalTag).filter_by(is_active=True).order_by(GlobalTag.name.asc())
    ).all()
    users = db.session.scalars(
        db.select(User).filter_by(active=True).order_by(User.display_name.asc())
    ).all()

    return render_template(
        "tasks/list.html",
        tasks=tasks,
        deadline_alerts=deadline_alerts,
        projects=projects,
        tags=tags,
        users=users,
        selected_project_id=project_id,
        selected_status=status_filter,
        selected_priority=priority_filter,
        selected_assignee_id=assignee_id,
        selected_tag_id=tag_id,
        priorities=["LOW", "MEDIUM", "HIGH", "CRITICAL"],
        statuses=["TODO", "IN_PROGRESS", "BLOCKED", "DONE", "CANCELLED"],
        recurrence_rules=["NONE", "DAILY", "WEEKLY", "MONTHLY", "YEARLY"],
        today=date.today(),
    )


@tasks_bp.route("/board", methods=["GET"])
@require_permission("tasks", "READ")
def kanban_board():
    """Render 4-column visual Kanban Board (TODO, IN_PROGRESS, BLOCKED, DONE) with filters."""
    spawn_due_recurring_tasks()

    project_id = request.args.get("project_id", type=int)
    priority_filter = request.args.get("priority", "").strip().upper()
    assignee_id = request.args.get("assignee_id", type=int)
    tag_id = request.args.get("tag_id", type=int)

    filtered_tasks = query_filtered_tasks(
        project_id=project_id,
        priority=priority_filter,
        assignee_id=assignee_id,
        tag_id=tag_id,
    )

    columns = {
        "TODO": [],
        "IN_PROGRESS": [],
        "BLOCKED": [],
        "DONE": [],
    }
    column_minutes = {
        "TODO": 0,
        "IN_PROGRESS": 0,
        "BLOCKED": 0,
        "DONE": 0,
    }
    for task in filtered_tasks:
        if task.status in columns:
            columns[task.status].append(task)
            column_minutes[task.status] += task.estimated_minutes or 0

    deadline_alerts = get_task_deadline_alerts(assignee_id=assignee_id)

    projects = db.session.scalars(
        db.select(TaskProject).order_by(TaskProject.name.asc())
    ).all()
    tags = db.session.scalars(
        db.select(GlobalTag).filter_by(is_active=True).order_by(GlobalTag.name.asc())
    ).all()
    users = db.session.scalars(
        db.select(User).filter_by(active=True).order_by(User.display_name.asc())
    ).all()

    return render_template(
        "tasks/board.html",
        columns=columns,
        column_minutes=column_minutes,
        all_board_tasks=filtered_tasks,
        deadline_alerts=deadline_alerts,
        projects=projects,
        tags=tags,
        users=users,
        selected_project_id=project_id,
        selected_priority=priority_filter,
        selected_assignee_id=assignee_id,
        selected_tag_id=tag_id,
        priorities=["LOW", "MEDIUM", "HIGH", "CRITICAL"],
        statuses=["TODO", "IN_PROGRESS", "BLOCKED", "DONE", "CANCELLED"],
        recurrence_rules=["NONE", "DAILY", "WEEKLY", "MONTHLY", "YEARLY"],
        today=date.today(),
    )


@tasks_bp.route("/items/add", methods=["POST"])
@require_permission("tasks", "WRITE")
def add_task_item():
    """Create a new task item with duration conversion, recurrence, tags, and checklist lines."""
    try:
        title = request.form.get("title", "")
        project_id = request.form.get("project_id", type=int) or None
        description = request.form.get("description", "")
        priority = request.form.get("priority", "MEDIUM")
        assignee_id = request.form.get("assignee_id", type=int) or None
        due_date_str = request.form.get("due_date", "").strip()
        due_date = (
            datetime.strptime(due_date_str, "%Y-%m-%d").date() if due_date_str else None
        )

        duration_val = request.form.get("estimated_value", "").strip()
        duration_unit = request.form.get("estimated_unit", "minutes")
        estimated_minutes = convert_to_minutes(duration_val, duration_unit)

        recurrence_rule = request.form.get("recurrence_rule", "NONE")
        recurrence_interval = request.form.get("recurrence_interval", 1, type=int)

        tag_ids = request.form.getlist("tag_ids", type=int)
        inline_tags = request.form.get("inline_tags", "")

        raw_subtasks = request.form.get("subtasks_text", "")
        subtask_titles = [line.strip() for line in raw_subtasks.splitlines() if line.strip()]

        task = create_task(
            title=title,
            project_id=project_id,
            description=description,
            priority=priority,
            assignee_id=assignee_id,
            due_date=due_date,
            estimated_minutes=estimated_minutes,
            recurrence_rule=recurrence_rule,
            recurrence_interval=recurrence_interval,
            tag_ids=tag_ids,
            inline_tag_names=inline_tags,
            subtask_titles=subtask_titles,
        )
        flash(_("Task '%(title)s' created successfully.", title=task.title), "success")
    except (TaskServiceError, ValueError) as exc:
        flash(_("Could not create task: %(error)s", error=exc), "danger")

    return _redirect_back("tasks.task_list")


@tasks_bp.route("/items/<int:task_id>/edit", methods=["POST"])
@require_permission("tasks", "WRITE")
def edit_task_item(task_id: int):
    """Edit an existing task item, including its tags, recurrence, and estimated time."""
    try:
        title = request.form.get("title", "")
        project_id = request.form.get("project_id", type=int) or None
        description = request.form.get("description", "")
        priority = request.form.get("priority", "MEDIUM")
        status = request.form.get("status", "TODO")
        assignee_id = request.form.get("assignee_id", type=int) or None
        due_date_str = request.form.get("due_date", "").strip()
        due_date = (
            datetime.strptime(due_date_str, "%Y-%m-%d").date() if due_date_str else None
        )

        duration_val = request.form.get("estimated_value", "").strip()
        duration_unit = request.form.get("estimated_unit", "minutes")
        estimated_minutes = convert_to_minutes(duration_val, duration_unit)

        recurrence_rule = request.form.get("recurrence_rule", "NONE")
        recurrence_interval = request.form.get("recurrence_interval", 1, type=int)

        tag_ids = request.form.getlist("tag_ids", type=int)
        inline_tags = request.form.get("inline_tags", "")

        task = update_task(
            task_id=task_id,
            title=title,
            project_id=project_id,
            description=description,
            priority=priority,
            status=status,
            assignee_id=assignee_id,
            due_date=due_date,
            estimated_minutes=estimated_minutes,
            recurrence_rule=recurrence_rule,
            recurrence_interval=recurrence_interval,
            tag_ids=tag_ids,
            inline_tag_names=inline_tags,
        )
        flash(_("Task '%(title)s' updated.", title=task.title), "success")
    except (TaskServiceError, ValueError) as exc:
        flash(_("Could not update task: %(error)s", error=exc), "danger")

    return _redirect_back("tasks.task_list")


@tasks_bp.route("/items/<int:task_id>/status", methods=["POST"])
@require_permission("tasks", "WRITE")
def change_task_status(task_id: int):
    """Quickly transition a task's status (spawns next recurring instance if marked DONE)."""
    new_status = request.form.get("status", "TODO")
    try:
        task, spawned = set_task_status(task_id, new_status)
        if spawned:
            flash(_("Task '%(title)s' marked DONE. Next recurring instance scheduled for %(due_date)s.", title=task.title, due_date=spawned.due_date), "success")
        else:
            flash(_("Task '%(title)s' status changed to %(status)s.", title=task.title, status=task.status), "info")
    except TaskServiceError as exc:
        flash(_("Could not change status: %(error)s", error=exc), "danger")

    return _redirect_back("tasks.task_list")

@tasks_bp.route("/items/<int:task_id>/subtasks/add", methods=["POST"])
@require_permission("tasks", "WRITE")
def add_task_subtask(task_id: int):
    """Add a new checklist item to an existing task and keep the checklist modal open."""
    title = request.form.get("title", "")
    try:
        sub = add_subtask(task_id, title)
        flash(_("Added checklist item '%(title)s'.", title=sub.title), "success")
    except TaskServiceError as exc:
        flash(_("Could not add checklist item: %(error)s", error=exc), "danger")

    return _redirect_back("tasks.task_list", open_checklist_id=task_id, focus_checklist_input=True)



@tasks_bp.route("/subtasks/<int:subtask_id>/toggle", methods=["POST"])
@require_permission("tasks", "WRITE")
def toggle_task_subtask(subtask_id: int):
    """Toggle completion state of a checklist item and keep the checklist modal open."""
    task_id = None
    try:
        sub = toggle_subtask(subtask_id)
        task_id = sub.task_id
    except TaskServiceError as exc:
        flash(_("Could not update checklist item: %(error)s", error=exc), "danger")

    return _redirect_back("tasks.task_list", open_checklist_id=task_id, focus_checklist_input=False)


@tasks_bp.route("/subtasks/<int:subtask_id>/delete", methods=["POST"])
@require_permission("tasks", "WRITE")
def delete_task_subtask(subtask_id: int):
    """Delete a checklist item and keep the checklist modal open."""
    from app.models.task import TaskSubtask

    existing_sub = db.session.get(TaskSubtask, subtask_id)
    task_id = existing_sub.task_id if existing_sub else None
    try:
        delete_subtask(subtask_id)
        flash(_("Checklist item removed."), "info")
    except TaskServiceError as exc:
        flash(_("Could not delete checklist item: %(error)s", error=exc), "danger")

    return _redirect_back("tasks.task_list", open_checklist_id=task_id, focus_checklist_input=False)


@tasks_bp.route("/quick-add", methods=["POST"])
@require_permission("tasks", "WRITE")
def quick_add_task():
    """Quickly capture a task using default user project and pending capture rules."""
    from app.services.task_service import create_task

    try:
        title = request.form.get("title", "").strip()
        if not title:
            raise TaskServiceError("Task title is required.")

        # Use user's default project if not explicitly provided
        project_id = request.form.get("project_id", type=int) or current_user.default_project_id
        
        # Determine initial status based on user preference
        initial_status = "TODO" # Quick capture always starts as TODO, but we can flag or handle pending if needed
        # Note: If quick_task_pending is True, we can assign a tag or flag. Let's set priority to MEDIUM and assign to self.
        
        task = create_task(
            title=title,
            project_id=project_id,
            priority="MEDIUM",
            assignee_id=current_user.id,
        )

        # If user configured quick tasks to start as pending review, we can add a 'Pending Review' tag or note
        if getattr(current_user, "quick_task_pending", False):
            from app.services.task_service import get_or_create_global_tag
            pending_tag = get_or_create_global_tag("Pending Review", color_code="#ffc107", icon_class="bi-clock")
            if pending_tag not in task.tags:
                task.tags.append(pending_tag)
                db.session.commit()

        flash(_("Quick task '%(title)s' captured successfully.", title=task.title), "success")
    except (TaskServiceError, ValueError) as exc:
        flash(_("Could not capture quick task: %(error)s", error=exc), "danger")

    # Support redirect back to desktop ('next' parameter) or tasks workspace
    next_url = request.form.get("next") or url_for("tasks.kanban_board")
    return redirect(next_url)
