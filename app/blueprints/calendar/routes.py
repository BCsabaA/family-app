"""Routes for Family Calendar (Naptár): Monthly Grid, Agenda View, 5-Layer Timeline, Event CRUD, and 1-Click Task Spawn (v9.4.0)."""
from datetime import date, datetime, time, timedelta
from flask_login import current_user
from flask_babel import gettext as _
from app.blueprints.calendar import calendar_bp
from app.decorators import require_permission
from app.extensions import db
from app.models.calendar import CalendarCategory, CalendarEvent
from app.models.document import DocumentRecord
from app.models.note import Note
from app.models.tag import GlobalTag
from app.models.task import TaskItem, TaskProject
from app.models.user import User
from app.services.task_service import resolve_tags
from flask import Response, abort, flash, redirect, render_template, request, url_for


from app.services.calendar_service import (
    build_ics_calendar,
    build_month_grid,
    get_unified_calendar_entries,
    get_weekday_headers,
    format_month_label,
)


ALL_LAYERS = ("events", "tasks", "documents", "finance", "inventory", "holidays", "orders")
DEFAULT_LAYERS = {"events", "tasks", "documents", "finance", "holidays", "orders"}


def _parse_event_datetimes(start_date_str: str, start_time_str: str, end_date_str: str, end_time_str: str, is_all_day: bool):
    """Parse form date/time strings into (start_at, end_at) naive datetimes."""
    s_date = date.fromisoformat(start_date_str.strip())
    e_date = date.fromisoformat(end_date_str.strip()) if end_date_str.strip() else s_date
    if e_date < s_date:
        e_date = s_date

    if is_all_day:
        return datetime.combine(s_date, time.min), datetime.combine(e_date, time(23, 59))

    s_time = time.fromisoformat(start_time_str.strip()) if start_time_str.strip() else time(9, 0)
    e_time = time.fromisoformat(end_time_str.strip()) if end_time_str.strip() else time(10, 0)
    start_at = datetime.combine(s_date, s_time)
    end_at = datetime.combine(e_date, e_time)
    if end_at < start_at:
        end_at = start_at + timedelta(hours=1)
    return start_at, end_at


@calendar_bp.route("/", methods=["GET"])
@require_permission("calendar", "READ")
def index():
    """Render Family Calendar in Monthly Grid or Agenda List view with toggleable module layers."""
    today = date.today()
    year = request.args.get("year", today.year, type=int)
    month = request.args.get("month", today.month, type=int)
    if month < 1 or month > 12:
        month = today.month
    view_mode = request.args.get("view", "month").strip().lower()
    if view_mode not in ("month", "agenda"):
        view_mode = "month"

    # Active layers: if `layers` query param is present use it; otherwise use DEFAULT_LAYERS
    raw_layers = request.args.getlist("layer")
    if raw_layers:
        active_layers = {l.strip().lower() for l in raw_layers if l.strip().lower() in ALL_LAYERS}
    elif request.args.get("layers_submitted") == "1":
        active_layers = set()
    else:
        active_layers = set(DEFAULT_LAYERS)

    q = request.args.get("q", "").strip()
    category_id = request.args.get("category_id", type=int)
    member_id = request.args.get("member_id", type=int)
    project_id = request.args.get("project_id", type=int)
    tag_id = request.args.get("tag_id", type=int)

    first_weekday = getattr(current_user, "week_start_day", 0) or 0
    weeks = build_month_grid(year, month, first_weekday=first_weekday)
    weekday_headers = get_weekday_headers(first_weekday=first_weekday)

    if view_mode == "agenda":
        range_start = today
        range_end = today + timedelta(days=30)
    else:
        range_start = weeks[0][0]
        range_end = weeks[-1][-1]

    entries_by_day = get_unified_calendar_entries(
        range_start=range_start,
        range_end=range_end,
        layers=active_layers,
        q=q,
        category_id=category_id,
        member_id=member_id,
        project_id=project_id,
        tag_id=tag_id,
    )

    agenda_days = [today + timedelta(days=i) for i in range(31)]

    # Prev / Next month navigation helpers
    prev_year, prev_month = (year - 1, 12) if month == 1 else (year, month - 1)
    next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)

    categories = db.session.scalars(
        db.select(CalendarCategory).filter_by(is_active=True).order_by(CalendarCategory.name.asc())
    ).all()
    users = db.session.scalars(db.select(User).order_by(User.display_name.asc())).all()
    projects = db.session.scalars(
        db.select(TaskProject).filter_by(is_active=True).order_by(TaskProject.code.asc())
    ).all()
    tags = db.session.scalars(
        db.select(GlobalTag).filter_by(is_active=True).order_by(GlobalTag.name.asc())
    ).all()
    notes_list = db.session.scalars(db.select(Note).order_by(Note.updated_at.desc())).all()
    documents_list = db.session.scalars(
        db.select(DocumentRecord).filter_by(status="ACTIVE").order_by(DocumentRecord.title.asc())
    ).all()

    # Collect unique CalendarEvent objects visible in this view for edit modals
    visible_events_map: dict[int, CalendarEvent] = {}
    for day_items in entries_by_day.values():
        for it in day_items:
            if it["event_obj"] is not None:
                visible_events_map[it["event_obj"].id] = it["event_obj"]

    return render_template(
        "calendar/index.html",
        today=today,
        year=year,
        month=month,
        month_label=format_month_label(year, month),
        prev_year=prev_year,
        prev_month=prev_month,
        next_year=next_year,
        next_month=next_month,
        view_mode=view_mode,
        weeks=weeks,
        weekday_headers=weekday_headers,
        active_layers=active_layers,
        entries_by_day=entries_by_day,
        agenda_days=agenda_days,
        visible_events=list(visible_events_map.values()),
        categories=categories,
        users=users,
        projects=projects,
        tags=tags,
        notes_list=notes_list,
        documents_list=documents_list,
    )


@calendar_bp.route("/add", methods=["POST"])
@require_permission("calendar", "WRITE")
def add_event():
    """Create a new CalendarEvent."""
    title = (request.form.get("title") or "").strip()
    start_date_str = request.form.get("start_date", "").strip()
    if not title or not start_date_str:
        flash(_("Event title and start date are required."), "danger")
        return redirect(url_for("calendar.index"))

    is_all_day = request.form.get("is_all_day") == "1"
    try:
        start_at, end_at = _parse_event_datetimes(
            start_date_str,
            request.form.get("start_time", ""),
            request.form.get("end_date", ""),
            request.form.get("end_time", ""),
            is_all_day,
        )
    except ValueError:
        flash(_("Invalid date or time format."), "danger")
        return redirect(url_for("calendar.index"))

    ev = CalendarEvent(
        title=title[:160],
        category_id=request.form.get("category_id", type=int) or None,
        start_at=start_at,
        end_at=end_at,
        is_all_day=is_all_day,
        location=(request.form.get("location") or "").strip()[:200] or None,
        description=(request.form.get("description") or "").strip() or None,
        recurrence_rule=(request.form.get("recurrence_rule") or "").strip().upper() or None,
        owner_id=request.form.get("owner_id", type=int) or current_user.id,
        project_id=request.form.get("project_id", type=int) or None,
        note_id=request.form.get("note_id", type=int) or None,
        document_id=request.form.get("document_id", type=int) or None,
        created_by_id=current_user.id,
    )

    participant_ids = [int(uid) for uid in request.form.getlist("participant_ids") if uid.isdigit()]
    if participant_ids:
        ev.participants = list(
            db.session.scalars(db.select(User).filter(User.id.in_(participant_ids))).all()
        )

    tag_ids = [int(tid) for tid in request.form.getlist("tag_ids") if tid.isdigit()]
    inline_tags = request.form.get("inline_tags", "")
    ev.tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tags)

    db.session.add(ev)
    db.session.commit()
    flash(_("Event '%(title)s' added to calendar.", title=ev.title), "success")
    return redirect(url_for("calendar.index", year=start_at.year, month=start_at.month))


@calendar_bp.route("/<int:event_id>/edit", methods=["POST"])
@require_permission("calendar", "WRITE")
def edit_event(event_id: int):
    """Update an existing CalendarEvent."""
    ev = db.session.get(CalendarEvent, event_id)
    if ev is None:
        abort(404)

    title = (request.form.get("title") or "").strip()
    start_date_str = request.form.get("start_date", "").strip()
    if not title or not start_date_str:
        flash(_("Event title and start date are required."), "danger")
        return redirect(url_for("calendar.index"))

    is_all_day = request.form.get("is_all_day") == "1"
    try:
        start_at, end_at = _parse_event_datetimes(
            start_date_str,
            request.form.get("start_time", ""),
            request.form.get("end_date", ""),
            request.form.get("end_time", ""),
            is_all_day,
        )
    except ValueError:
        flash(_("Invalid date or time format."), "danger")
        return redirect(url_for("calendar.index"))

    ev.title = title[:160]
    ev.category_id = request.form.get("category_id", type=int) or None
    ev.start_at = start_at
    ev.end_at = end_at
    ev.is_all_day = is_all_day
    ev.location = (request.form.get("location") or "").strip()[:200] or None
    ev.description = (request.form.get("description") or "").strip() or None
    ev.recurrence_rule = (request.form.get("recurrence_rule") or "").strip().upper() or None
    ev.owner_id = request.form.get("owner_id", type=int) or current_user.id
    ev.project_id = request.form.get("project_id", type=int) or None
    ev.note_id = request.form.get("note_id", type=int) or None
    ev.document_id = request.form.get("document_id", type=int) or None

    participant_ids = [int(uid) for uid in request.form.getlist("participant_ids") if uid.isdigit()]
    ev.participants = (
        list(db.session.scalars(db.select(User).filter(User.id.in_(participant_ids))).all())
        if participant_ids
        else []
    )

    tag_ids = [int(tid) for tid in request.form.getlist("tag_ids") if tid.isdigit()]
    inline_tags = request.form.get("inline_tags", "")
    ev.tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tags)

    db.session.commit()
    flash(_("Event '%(title)s' updated.", title=ev.title), "success")
    return redirect(url_for("calendar.index", year=start_at.year, month=start_at.month))


@calendar_bp.route("/<int:event_id>/delete", methods=["POST"])
@require_permission("calendar", "WRITE")
def delete_event(event_id: int):
    """Delete a CalendarEvent."""
    ev = db.session.get(CalendarEvent, event_id)
    if ev is None:
        abort(404)
    yr, mo = ev.start_at.year, ev.start_at.month
    db.session.delete(ev)
    db.session.commit()
    flash(_("Calendar event deleted."), "info")
    return redirect(url_for("calendar.index", year=yr, month=mo))


@calendar_bp.route("/<int:event_id>/create-task", methods=["POST"])
@require_permission("calendar", "WRITE")
def create_task_from_event(event_id: int):
    """1-click spawn a preparation TaskItem from a CalendarEvent."""
    ev = db.session.get(CalendarEvent, event_id)
    if ev is None:
        abort(404)

    task = TaskItem(
        title=str(_("Preparation: %(title)s", title=ev.title))[:200],
        description=ev.description or str(_("Calendar event: %(title)s (%(date)s)", title=ev.title, date=ev.start_date)),
        status="TODO",
        priority="MEDIUM",
        due_date=ev.start_date,
        project_id=ev.project_id,
        document_id=ev.document_id,
        creator_id=current_user.id,
        assignee_id=ev.owner_id or current_user.id,
    )
    for t in ev.tags:
        task.tags.append(t)

    db.session.add(task)
    db.session.commit()
    flash(_("Preparation task '%(title)s' created in Task Manager.", title=task.title), "success")
    return redirect(url_for("calendar.index", year=ev.start_at.year, month=ev.start_at.month))

@calendar_bp.route("/export.ics", methods=["GET"])
@require_permission("calendar", "READ")
def export_all_ics():
    """Export all Family Calendar events as a downloadable .ics (iCalendar) file (v9.5.0)."""
    events = db.session.scalars(
        db.select(CalendarEvent).order_by(CalendarEvent.start_at.asc())
    ).all()
    ics_text = build_ics_calendar(events, cal_name="family-app Family Calendar")
    return Response(
        ics_text,
        mimetype="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="family_calendar.ics"'},
    )


@calendar_bp.route("/<int:event_id>/export.ics", methods=["GET"])
@require_permission("calendar", "READ")
def export_event_ics(event_id: int):
    """Export a single CalendarEvent as a downloadable .ics file (v9.5.0)."""
    ev = db.session.get(CalendarEvent, event_id)
    if ev is None:
        abort(404)
    ics_text = build_ics_calendar([ev], cal_name=ev.title)
    return Response(
        ics_text,
        mimetype="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="event_{ev.id}.ics"'},
    )
