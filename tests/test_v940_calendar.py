"""Integration tests for v9.4.0 Family Calendar: clickable taskbar clock, week_start_day preference, Master Data categories, 5-layer timeline, and 1-click task spawn."""
from datetime import date, timedelta
from decimal import Decimal
from app.cli import ensure_currencies_and_countries, ensure_default_apps, ensure_default_units
from app.extensions import db
from app.models.calendar import CalendarCategory, CalendarEvent
from app.models.document import DocumentRecord, DocumentType
from app.models.finance import RecurringTransaction
from app.models.inventory import InventoryBatch, InventoryBin, InventoryItem, InventoryLocation, InventoryUnit
from app.models.task import TaskItem
from app.models.user import User


def test_v940_calendar_clock_link_week_start_pref_layers_and_event_crud(client, app):
    """Verify taskbar clock link, week_start_day setting, CalendarCategory Master Data, Event CRUD, 5 layers, and 1-click task spawn."""
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="v940_admin", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "v940_admin", "password": "pass123"})

    # 1. Taskbar clock links to /calendar/
    desk_resp = client.get("/")
    assert desk_resp.status_code == 200
    assert b'href="/calendar/"' in desk_resp.data
    assert b'id="taskbarClock"' in desk_resp.data

    # 2. User preference: set week_start_day = 6 (Sunday)
    pref_resp = client.post("/settings", data={"week_start_day": "6"}, follow_redirects=True)
    assert pref_resp.status_code == 200
    db.session.refresh(admin)
    assert admin.week_start_day == 6

    # 3. Master Data Hub: Calendar Categories CRUD
    cc_resp = client.post(
        "/master-data/calendar-categories/save",
        data={"name": "Sport / Edzés", "icon_class": "bi-bicycle", "color_code": "#10b981"},
        follow_redirects=True,
    )
    assert cc_resp.status_code == 200
    cat = db.session.scalar(db.select(CalendarCategory).filter_by(name="Sport / Edzés"))
    assert cat is not None

    # 4. Seed cross-module items on today's date to verify all 5 layers
    today = date.today()
    doc_type = db.session.scalar(db.select(DocumentType))
    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))
    loc = InventoryLocation(code="FRIDGE", name="Fridge")
    bin_obj = InventoryBin(location=loc, name="Door")
    item = InventoryItem(name="Fresh Milk", unit_id=unit_pcs.id, is_stocked=True, is_active=True)
    db.session.add_all([loc, bin_obj, item])
    db.session.flush()

    db.session.add_all([
        TaskItem(title="Pay Water Bill Task", status="TODO", priority="HIGH", due_date=today, creator_id=admin.id, assignee_id=admin.id),
        DocumentRecord(title="Pass Expiry Doc", doc_type_id=doc_type.id, owner_id=admin.id, valid_until=today, status="ACTIVE"),
        RecurringTransaction(title="Internet Sub", transaction_type="EXPENSE", estimated_amount=Decimal("8500.00"), currency_code="HUF", recurrence_rule="MONTHLY", day_of_month=today.day, is_active=True),
        InventoryBatch(item_id=item.id, bin_id=bin_obj.id, quantity=Decimal("1"), expiration_date=today),
    ])
    db.session.commit()

    # 5. Create a CalendarEvent via POST /calendar/add
    add_resp = client.post(
        "/calendar/add",
        data={
            "title": "Családi Kerékpártúra",
            "category_id": str(cat.id),
            "is_all_day": "1",
            "start_date": today.isoformat(),
            "end_date": (today + timedelta(days=1)).isoformat(),
            "location": "Balaton",
            "owner_id": str(admin.id),
        },
        follow_redirects=True,
    )
    assert add_resp.status_code == 200
    ev = db.session.scalar(db.select(CalendarEvent).filter_by(title="Családi Kerékpártúra"))
    assert ev is not None

    # 6. Verify Monthly Grid (starting with Sunday 'V') + all 5 layers enabled
    cal_resp = client.get(
        f"/calendar/?year={today.year}&month={today.month}&view=month&layers_submitted=1"
        "&layer=events&layer=tasks&layer=documents&layer=finance&layer=inventory"
    )
    assert cal_resp.status_code == 200
    html = cal_resp.data.decode("utf-8")
    assert "Családi Kerékpártúra" in html
    assert "Pay Water Bill Task" in html
    assert "Expires: Pass Expiry Doc" in html
    assert "Internet Sub" in html
    assert "Best before: Fresh Milk" in html
    # Sunday-first header check ('Sun' appears before 'Mon' in weekday header strip)
    header_slice = html[html.index("cal-grid mb-2"):html.index("cal-grid mb-2") + 300]
    assert header_slice.index(">Sun<") < header_slice.index(">Mon<")

    # 7. Verify Agenda View renders cleanly
    agenda_resp = client.get("/calendar/?view=agenda")
    assert agenda_resp.status_code == 200
    assert b"Upcoming Agenda" in agenda_resp.data

    # 8. 1-Click Create Task from Event
    spawn_resp = client.post(f"/calendar/{ev.id}/create-task", follow_redirects=True)
    assert spawn_resp.status_code == 200
    spawned = db.session.scalar(db.select(TaskItem).filter(TaskItem.title.ilike("%Családi Kerékpártúra%")))
    assert spawned is not None
    assert spawned.due_date == today
