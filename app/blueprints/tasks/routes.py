"""Task Manager routes (Projects Overview & Global Tags Management - v2.3.0)."""
from datetime import datetime
from flask import abort, flash, redirect, render_template, request, url_for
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
    create_project,
    get_or_create_global_tag,
    get_project_progress,
    resolve_tags,
    slugify_tag,
    spawn_due_recurring_tasks,
)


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

    return render_template(
        "tasks/index.html",
        project_cards=project_cards,
        tags=tags,
        users=users,
        inbox_count=inbox_count,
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
        flash(f"Project '{proj.name}' ({proj.code}) created successfully.", "success")
    except (TaskServiceError, ValueError) as exc:
        flash(f"Could not create project: {exc}", "danger")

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
        flash(f"Updated project '{project.name}'.", "success")
    except (TaskServiceError, ValueError) as exc:
        db.session.rollback()
        flash(f"Could not update project: {exc}", "danger")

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
        flash(f"Global tag '#{tag.slug}' is ready.", "success")
    except TaskServiceError as exc:
        flash(f"Could not create tag: {exc}", "danger")

    return redirect(url_for("tasks.index"))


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
        flash("Valid tag name is required.", "warning")
        return redirect(url_for("tasks.index"))

    tag.name = name[:64]
    tag.slug = slugify_tag(name)[:64]
    tag.color_code = (color_code or "#0dcaf0")[:32]
    tag.icon_class = (icon_class or "bi-tag-fill")[:64]
    tag.description = description[:255] if description else None
    tag.is_active = is_active

    db.session.commit()
    flash(f"Updated global tag '#{tag.slug}'.", "success")
    return redirect(url_for("tasks.index"))
