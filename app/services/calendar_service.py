"""Service layer for Family Calendar: default categories, month matrix, and 5-layer unified timeline (v9.4.0)."""
from __future__ import annotations

import calendar as pycal
from datetime import date, timedelta
from flask import url_for
from flask_babel import gettext as _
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
    """Return 7 localized short weekday labels rotated to start at `first_weekday` (0=Monday, 6=Sunday)."""
    fw = first_weekday if first_weekday in range(7) else 0
    names = [str(_("Mon")), str(_("Tue")), str(_("Wed")), str(_("Thu")), str(_("Fri")), str(_("Sat")), str(_("Sun"))]
    return [names[(fw + i) % 7] for i in range(7)]


def format_month_label(year: int, month: int) -> str:
    """Return a localized Year + Month label independent of OS C-locale."""
    months = [
        _("January"), _("February"), _("March"), _("April"),
        _("May"), _("June"), _("July"), _("August"),
        _("September"), _("October"), _("November"), _("December"),
    ]
    m_name = str(months[(month - 1) % 12])
    return str(_("%(year)d %(month)s", year=year, month=m_name))

def build_month_grid(year: int, month: int, first_weekday: int = 0) -> list[list[date]]:
    """Return list of weeks (each a list of 7 `date` objects) for the given month."""
    fw = first_weekday if first_weekday in range(7) else 0
    cal = pycal.Calendar(firstweekday=fw)
    return cal.monthdatescalendar(year, month)

def _easter_sunday(year: int) -> date:
    """Compute Gregorian Easter Sunday using the Anonymous Gregorian algorithm."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def get_hungarian_holidays(year: int) -> dict[date, str]:
    """Return Hungarian public holidays (fixed + movable Easter/Pentecost) for `year`."""
    easter = _easter_sunday(year)
    return {
        date(year, 1, 1): "Újév",
        date(year, 3, 15): "Nemzeti ünnep",
        easter - timedelta(days=2): "Nagypéntek",
        easter: "Húsvétvasárnap",
        easter + timedelta(days=1): "Húsvéthétfő",
        date(year, 5, 1): "A munka ünnepe",
        easter + timedelta(days=49): "Pünkösdvasárnap",
        easter + timedelta(days=50): "Pünkösdhétfő",
        date(year, 8, 20): "Államalapítás ünnepe",
        date(year, 10, 23): "1956-os forradalom ünnepe",
        date(year, 11, 1): "Mindenszentek",
        date(year, 12, 25): "Karácsony (1. nap)",
        date(year, 12, 26): "Karácsony (2. nap)",
    }


def _expand_event_occurrences(ev: CalendarEvent, range_start: date, range_end: date) -> list[tuple[date, date, int | None]]:
    """Expand a CalendarEvent into `(occ_start, occ_end, anniversary_years)` tuples overlapping `[range_start, range_end]`."""
    s_date = ev.start_date
    e_date = ev.end_date or s_date
    if not s_date:
        return []
    duration = max((e_date - s_date).days, 0)
    rule = (ev.recurrence_rule or "").strip().upper()

    if rule not in ("WEEKLY", "MONTHLY", "YEARLY"):
        if e_date < range_start or s_date > range_end:
            return []
        return [(s_date, e_date, None)]

    occurrences: list[tuple[date, date, int | None]] = []

    if rule == "WEEKLY":
        if s_date > range_end:
            return []
        cur = s_date
        if cur + timedelta(days=duration) < range_start:
            skip_weeks = (range_start - (cur + timedelta(days=duration))).days // 7
            cur += timedelta(days=skip_weeks * 7)
        while cur <= range_end:
            occ_end = cur + timedelta(days=duration)
            if occ_end >= range_start:
                occurrences.append((cur, occ_end, None))
            cur += timedelta(days=7)

    elif rule == "MONTHLY":
        if s_date > range_end:
            return []
        yr, mo = max((s_date.year, s_date.month), (range_start.year, range_start.month))
        # Step back 1 month in case a multi-day event started at the end of previous month
        if (yr, mo) > (s_date.year, s_date.month):
            yr, mo = (yr - 1, 12) if mo == 1 else (yr, mo - 1)
        while (yr, mo) <= (range_end.year, range_end.month):
            last_d = pycal.monthrange(yr, mo)[1]
            occ_start = date(yr, mo, min(s_date.day, last_d))
            occ_end = occ_start + timedelta(days=duration)
            if occ_start >= s_date and occ_end >= range_start and occ_start <= range_end:
                occurrences.append((occ_start, occ_end, None))
            yr, mo = (yr + 1, 1) if mo == 12 else (yr, mo + 1)

    elif rule == "YEARLY":
        if s_date > range_end:
            return []
        for yr in range(max(s_date.year, range_start.year - 1), range_end.year + 1):
            last_d = pycal.monthrange(yr, s_date.month)[1]
            occ_start = date(yr, s_date.month, min(s_date.day, last_d))
            occ_end = occ_start + timedelta(days=duration)
            if occ_start >= s_date and occ_end >= range_start and occ_start <= range_end:
                years_elapsed = yr - s_date.year
                occurrences.append((occ_start, occ_end, years_elapsed if years_elapsed > 0 else None))

    return occurrences


def _ics_escape(val: str) -> str:
    return (val or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def build_ics_calendar(events: list[CalendarEvent], cal_name: str = "family-app Calendar") -> str:
    """Serialize one or more CalendarEvent records into an RFC 5545 iCalendar (.ics) string."""
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//family-app//Family Calendar//HU",
        f"X-WR-CALNAME:{_ics_escape(cal_name)}",
    ]
    for ev in events:
        if not ev.start_at:
            continue
        lines.append("BEGIN:VEVENT")
        lines.append(f"UID:family-app-event-{ev.id}@local")
        if ev.is_all_day:
            s_d = ev.start_date
            e_d = (ev.end_date or s_d) + timedelta(days=1)
            lines.append(f"DTSTART;VALUE=DATE:{s_d.strftime('%Y%m%d')}")
            lines.append(f"DTEND;VALUE=DATE:{e_d.strftime('%Y%m%d')}")
        else:
            lines.append(f"DTSTART:{ev.start_at.strftime('%Y%m%dT%H%M%S')}")
            end_dt = ev.end_at or (ev.start_at + timedelta(hours=1))
            lines.append(f"DTEND:{end_dt.strftime('%Y%m%dT%H%M%S')}")
        lines.append(f"SUMMARY:{_ics_escape(ev.title)}")
        if ev.location:
            lines.append(f"LOCATION:{_ics_escape(ev.location)}")
        if ev.description:
            lines.append(f"DESCRIPTION:{_ics_escape(ev.description)}")
        if ev.recurrence_rule in ("WEEKLY", "MONTHLY", "YEARLY"):
            lines.append(f"RRULE:FREQ={ev.recurrence_rule}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"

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
            time_label = str(_("All day")) if ev.is_all_day else ev.start_at.strftime("%H:%M")
            color = ev.category.color_code if ev.category else "#0d6efd"
            icon = ev.category.icon_class if ev.category else "bi-calendar-event"
            for occ_start, occ_end, anniv_years in _expand_event_occurrences(ev, range_start, range_end):
                disp_title = f"{ev.title} ({anniv_years}.)" if anniv_years else ev.title
                for day in _iter_dates(occ_start, occ_end, range_start, range_end):
                    _add(
                        day,
                        {
                            "layer": "events",
                            "id": ev.id,
                            "title": disp_title,
                            "time_label": time_label,
                            "color": color,
                            "icon": icon,
                            "subtitle": ev.location or (ev.category.name if ev.category else str(_("Event"))),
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
                    "time_label": str(_(t.priority)),
                    "color": "#20c997",
                    "icon": "bi-check2-square",
                    "subtitle": str(_("Task (%(status)s)", status=_(t.status))),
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
                    "title": str(_("Expires: %(title)s", title=doc.title)),
                    "time_label": str(_("Expiry")),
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
                        "time_label": str(_(rec.transaction_type)),
                        "color": "#198754" if rec.transaction_type == "INCOME" else "#ffc107",
                        "icon": "bi-wallet2",
                        "subtitle": str(_("Recurring (%(rule)s)", rule=_(rec.recurrence_rule))),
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
                    "title": str(_("Best before: %(item)s", item=item_name)),
                    "time_label": f"{b.quantity} {b.item.unit.code if b.item and b.item.unit else ''}",
                    "color": "#fd7e14",
                    "icon": "bi-box-seam",
                    "subtitle": f"{b.bin.location.name} > {b.bin.name}" if b.bin and b.bin.location else str(_("Inventory")),
                    "url": url_for("inventory.stock_dashboard"),
                    "event_obj": None,
                },
            )

    # 6. HUNGARIAN PUBLIC HOLIDAYS LAYER
    if "holidays" in layers and not category_id and not member_id and not project_id and not tag_id:
        for yr in range(range_start.year, range_end.year + 1):
            for h_date, h_name in get_hungarian_holidays(yr).items():
                if q_low and q_low not in h_name.lower():
                    continue
                _add(
                    h_date,
                    {
                        "layer": "holidays",
                        "id": f"hu-{h_date.isoformat()}",
                        "title": h_name,
                        "time_label": str(_("Holiday")),
                        "color": "#dc3545",
                        "icon": "bi-flag-fill",
                        "subtitle": str(_("Hungarian public holiday")),
                        "url": None,
                        "event_obj": None,
                    },
                )

    # 7. ONLINE ORDERS (EXPECTED DELIVERY & PICKUP DEADLINES — v10.4.0)
    if "orders" in layers and not category_id and not member_id and not project_id and not tag_id:
        from app.models.shopping import OnlineOrder

        active_orders = db.session.scalars(
            db.select(OnlineOrder).filter(
                OnlineOrder.status.notin_(("DELIVERED", "CANCELLED")),
                db.or_(
                    db.and_(
                        OnlineOrder.expected_delivery_date.is_not(None),
                        OnlineOrder.expected_delivery_date >= range_start,
                        OnlineOrder.expected_delivery_date <= range_end,
                    ),
                    db.and_(
                        OnlineOrder.pickup_deadline.is_not(None),
                        OnlineOrder.pickup_deadline >= range_start,
                        OnlineOrder.pickup_deadline <= range_end,
                    ),
                ),
            )
        ).all()
        for order in active_orders:
            vendor = order.vendor_payee.name if order.vendor_payee else "Online"
            ref = f" #{order.order_number}" if order.order_number else ""
            if q_low and q_low not in vendor.lower() and q_low not in (order.order_number or "").lower():
                continue
            if order.expected_delivery_date and range_start <= order.expected_delivery_date <= range_end:
                _add(
                    order.expected_delivery_date,
                    {
                        "layer": "orders",
                        "id": f"order-deliv-{order.id}",
                        "title": str(_("Delivery: %(vendor)s%(ref)s", vendor=vendor, ref=ref)),
                        "time_label": str(_(order.delivery_type)),
                        "color": "#0dcaf0",
                        "icon": "bi-truck",
                        "subtitle": order.carrier_payee.name if order.carrier_payee else str(_("Online Order")),
                        "url": url_for("shopping.online_orders"),
                        "event_obj": None,
                    },
                )
            if order.pickup_deadline and range_start <= order.pickup_deadline <= range_end:
                code_part = f" [{order.pickup_code}]" if order.pickup_code else ""
                _add(
                    order.pickup_deadline,
                    {
                        "layer": "orders",
                        "id": f"order-pickup-{order.id}",
                        "title": str(_("Pickup deadline: %(vendor)s%(code)s", vendor=vendor, code=code_part)),
                        "time_label": str(_("Pickup")),
                        "color": "#e83e8c",
                        "icon": "bi-box2-heart-fill",
                        "subtitle": order.carrier_payee.name if order.carrier_payee else str(_("Online Order")),
                        "url": url_for("shopping.online_orders"),
                        "event_obj": None,
                    },
                )


    return by_day
