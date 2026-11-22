"""Service layer for Family Calendar: default categories, month matrix, and 5-layer unified timeline (v9.4.0)."""
from __future__ import annotations

import calendar as pycal
from datetime import date, timedelta
from flask import url_for
from app.extensions import db
from app.models.calendar import CalendarCategory, CalendarEvent
from app.models.document import DocumentRecord
from app.models.finance import RecurringTransaction
from app.models.inventory import InventoryBatch
from app.models.tag import GlobalTag
from app.models.task import TaskItem
from app.models.user import User

DEFAULT_CALENDAR_CATEGORIES = [
    ("Családi program", "bi-people-fill", "#0d6efd"),
    ("Egészség / Orvos", "bi-heart-pulse-fill", "#dc3545"),
    ("Óvoda / Iskola", "bi-backpack2-fill", "#fd7e14"),
    ("Születésnap / Névnap", "bi-cake2-fill", "#e83e8c"),
    ("Utazás / Szabadság", "bi-airplane-fill", "#20c997"),
    ("Autó / Karbantartás", "bi-car-front-fill", "#6c757d"),
    ("Munka / Hivatalos", "bi-briefcase-fill", "#6610f2"),
]

WEEKDAY_NAMES_SHORT = ["H", "K", "Sze", "Cs", "P", "Szo", "V"]


def ensure_default_calendar_categories() -> None:
    """Idempotently seed default CalendarCategory rows."""
    for name, icon_class, color_code in DEFAULT_CALENDAR_CATEGORIES:
        existing = db.session.scalar(db.select(CalendarCategory).filter_by(name=name))
        if not existing:
            db.session.add(
                CalendarCategory(
                    name=name,
                    icon_class=icon_class,
                    color_code=color_code,
                    is_active=True,
                )
            )
    db.session.commit()


def get_weekday_headers(first_weekday: int = 0) -> list[str]:
    """Return 7 short weekday labels rotated to start at `first_weekday` (0=Monday, 6=Sunday)."""
    fw = first_weekday if first_weekday in range(7) else 0
    return [WEEKDAY_NAMES_SHORT[(fw + i) % 7] for i in range(7)]


def build_month_grid(year: int, month: int, first_weekday: int = 0) -> list[list[date]]:
    """Return list of weeks (each a list of 7 `date` objects) for the given month."""
    fw = first_weekday if first_weekday in range(7) else 0
    cal = pycal.Calendar(firstweekday=fw)
    return cal.monthdatescalendar(year, month)


def _iter_dates(start_d: date, end_d: date, clip_start: date, clip_end: date):
    """Yield each date in [start_d, end_d] clipped to [clip_start, clip_end]."""
    cur = max(start_d, clip_start)
    stop = min(end_d, clip_end)
    while cur <= stop:
        yield cur
        cur += timedelta(days=1)


def get_unified_calendar_entries(
    *,
    range_start: date,
    range_end: date,
    layers: set[str],
    q: str = "",
    category_id: int | None = None,
    member_id: int | None = None,
    project_id: int | None = None,
    tag_id: int | None = None,
) -> dict[date, list[dict]]:
    """Collect and group calendar items from enabled layers into `{date: [entry_dict, ...]}`."""
    by_day: dict[date, list[dict]] = {}
    q_low = q.strip().lower()

    def _add(d: date, item: dict) -> None:
        if range_start <= d <= range_end:
            by_day.setdefault(d, []).append(item)

    # 1. OWN CALENDAR EVENTS LAYER
    if "events" in layers:
        stmt = db.select(CalendarEvent).order_by(CalendarEvent.start_at.asc(), CalendarEvent.id.asc())
        if category_id:
            stmt = stmt.filter(CalendarEvent.category_id == category_id)
        if project_id:
            stmt = stmt.filter(CalendarEvent.project_id == project_id)
        if tag_id:
            stmt = stmt.filter(CalendarEvent.tags.any(GlobalTag.id == tag_id))
        if member_id:
            stmt = stmt.filter(
                db.or_(
                    CalendarEvent.owner_id == member_id,
                    CalendarEvent.participants.any(User.id == member_id),
                )
            )
        events = db.session.scalars(stmt).all()
        for ev in events:
            if q_low and q_low not in (ev.title or "").lower() and q_low not in (ev.location or "").lower() and q_low not in (ev.description or "").lower():
                continue
            s_date = ev.start_date
            e_date = ev.end_date or s_date
            if not s_date or e_date < range_start or s_date > range_end:
                continue
            time_label = "All day" if ev.is_all_day else ev.start_at.strftime("%H:%M")
            color = ev.category.color_code if ev.category else "#0d6efd"
            icon = ev.category.icon_class if ev.category else "bi-calendar-event"
            for day in _iter_dates(s_date, e_date, range_start, range_end):
                _add(
                    day,
                    {
                        "layer": "events",
                        "id": ev.id,
                        "title": ev.title,
                        "time_label": time_label,
                        "color": color,
                        "icon": icon,
                        "subtitle": ev.location or (ev.category.name if ev.category else "Event"),
                        "url": None,
                        "event_obj": ev,
                    },
                )

    # 2. TASKS LAYER (incomplete tasks with due_date)
    if "tasks" in layers and not category_id:
        t_stmt = db.select(TaskItem).filter(
            TaskItem.due_date.is_not(None),
            TaskItem.due_date >= range_start,
            TaskItem.due_date <= range_end,
            TaskItem.status != "DONE",
        )
        if member_id:
            t_stmt = t_stmt.filter(TaskItem.assignee_id == member_id)
        if project_id:
            t_stmt = t_stmt.filter(TaskItem.project_id == project_id)
        if tag_id:
            t_stmt = t_stmt.filter(TaskItem.tags.any(GlobalTag.id == tag_id))
        for t in db.session.scalars(t_stmt).all():
            if q_low and q_low not in (t.title or "").lower():
                continue
            _add(
                t.due_date,
                {
                    "layer": "tasks",
                    "id": t.id,
                    "title": t.title,
                    "time_label": t.priority,
                    "color": "#20c997",
                    "icon": "bi-check2-square",
                    "subtitle": f"Task ({t.status})",
                    "url": url_for("tasks.kanban_board"),
                    "event_obj": None,
                },
            )

    # 3. DOCUMENTS EXPIRY LAYER
    if "documents" in layers and not category_id:
        d_stmt = db.select(DocumentRecord).filter(
            DocumentRecord.status == "ACTIVE",
            DocumentRecord.valid_until.is_not(None),
            DocumentRecord.valid_until >= range_start,
            DocumentRecord.valid_until <= range_end,
        )
        if member_id:
            d_stmt = d_stmt.filter(DocumentRecord.owner_id == member_id)
        if project_id:
            d_stmt = d_stmt.filter(DocumentRecord.project_id == project_id)
        if tag_id:
            d_stmt = d_stmt.filter(DocumentRecord.tags.any(GlobalTag.id == tag_id))
        for doc in db.session.scalars(d_stmt).all():
            if q_low and q_low not in (doc.title or "").lower():
                continue
            _add(
                doc.valid_until,
                {
                    "layer": "documents",
                    "id": doc.id,
                    "title": f"Lejár: {doc.title}",
                    "time_label": "Expiry",
                    "color": "#6f42c1",
                    "icon": "bi-file-earmark-lock2-fill",
                    "subtitle": doc.doc_type.name if doc.doc_type else "Document",
                    "url": url_for("documents.detail", doc_id=doc.id),
                    "event_obj": None,
                },
            )

    # 4. FINANCE RECURRING DUE DATES LAYER
    if "finance" in layers and not category_id and not member_id and not project_id and not tag_id:
        recs = db.session.scalars(
            db.select(RecurringTransaction).filter_by(is_active=True)
        ).all()
        # Generate due dates for each month overlapping [range_start, range_end]
        months_in_range: list[tuple[int, int]] = []
        cur_m = date(range_start.year, range_start.month, 1)
        while cur_m <= range_end:
            months_in_range.append((cur_m.year, cur_m.month))
            next_m = cur_m.month + 1
            cur_m = date(cur_m.year + (1 if next_m > 12 else 0), 1 if next_m > 12 else next_m, 1)

        for rec in recs:
            if q_low and q_low not in (rec.title or "").lower():
                continue
            for yr, mo in months_in_range:
                last_day = pycal.monthrange(yr, mo)[1]
                dom = min(max(int(rec.day_of_month or 1), 1), last_day)
                due_d = date(yr, mo, dom)
                _add(
                    due_d,
                    {
                        "layer": "finance",
                        "id": rec.id,
                        "title": f"{rec.title} ({rec.estimated_amount} {rec.currency_code})",
                        "time_label": rec.transaction_type,
                        "color": "#198754" if rec.transaction_type == "INCOME" else "#ffc107",
                        "icon": "bi-wallet2",
                        "subtitle": f"Recurring ({rec.recurrence_rule})",
                        "url": url_for("finance.index"),
                        "event_obj": None,
                    },
                )

    # 5. INVENTORY EXPIRY LAYER
    if "inventory" in layers and not category_id and not member_id and not project_id and not tag_id:
        batches = db.session.scalars(
            db.select(InventoryBatch).filter(
                InventoryBatch.quantity > 0,
                InventoryBatch.expiration_date.is_not(None),
                InventoryBatch.expiration_date >= range_start,
                InventoryBatch.expiration_date <= range_end,
            )
        ).all()
        for b in batches:
            item_name = b.item.name if b.item else "Stock Item"
            if q_low and q_low not in item_name.lower():
                continue
            _add(
                b.expiration_date,
                {
                    "layer": "inventory",
                    "id": b.id,
                    "title": f"Szavatosság: {item_name}",
                    "time_label": f"{b.quantity} {b.item.unit.code if b.item and b.item.unit else ''}",
                    "color": "#fd7e14",
                    "icon": "bi-box-seam",
                    "subtitle": f"{b.bin.location.name} > {b.bin.name}" if b.bin and b.bin.location else "Inventory",
                    "url": url_for("inventory.stock_dashboard"),
                    "event_obj": None,
                },
            )

    return by_day
