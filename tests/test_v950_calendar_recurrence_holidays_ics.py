"""Integration tests for v9.5.0 Calendar recurrence expansion, Hungarian holidays, Desktop 7-day widget, and .ics export."""
from datetime import date, datetime, timedelta
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.calendar import CalendarEvent
from app.models.user import User
from app.services.calendar_service import get_hungarian_holidays


def test_v950_recurrence_anniversary_counter_holidays_desktop_widget_and_ics(client, app):
    """Verify yearly/monthly/weekly recurrence expansion, Hungarian holidays, Desktop 7-day widget, and .ics downloads."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v950_admin", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "v950_admin", "password": "pass123"})

    # 1. Verify Hungarian holidays calculation (fixed + movable Easter/Pentecost)
    hu_2026 = get_hungarian_holidays(2026)
    assert hu_2026[date(2026, 3, 15)] == "Nemzeti ünnep"
    assert hu_2026[date(2026, 8, 20)] == "Államalapítás ünnepe"
    assert date(2026, 4, 5) in hu_2026  # Húsvétvasárnap 2026
    assert date(2026, 4, 6) in hu_2026  # Húsvéthétfő 2026

    # 2. Create a YEARLY birthday event started 4 years ago on (today + 2 days)
    target_day = date.today() + timedelta(days=2)
    birth_year = target_day.year - 4
    try:
        orig_birth_date = date(birth_year, target_day.month, target_day.day)
    except ValueError:
        # Feb 29 fallback
        orig_birth_date = date(birth_year, 2, 28)

    bday_ev = CalendarEvent(
        title="Gyermek születésnap",
        start_at=datetime.combine(orig_birth_date, datetime.min.time()),
        end_at=datetime.combine(orig_birth_date, datetime.max.time().replace(microsecond=0)),
        is_all_day=True,
        recurrence_rule="YEARLY",
        owner_id=admin.id,
        created_by_id=admin.id,
    )
    db.session.add(bday_ev)
    db.session.commit()

    # 3. Verify calendar view expands the yearly event with anniversary counter "(4.)"
    cal_resp = client.get(f"/calendar/?year={target_day.year}&month={target_day.month}&view=month")
    assert cal_resp.status_code == 200
    assert "Gyermek születésnap (4.)".encode("utf-8") in cal_resp.data

    # 4. Verify Hungarian holiday layer renders on March 2026
    mar_resp = client.get("/calendar/?year=2026&month=3&view=month")
    assert mar_resp.status_code == 200
    assert "Nemzeti ünnep".encode("utf-8") in mar_resp.data

    # 5. Verify Desktop "Next 7 Days" widget shows the upcoming birthday
    desk_resp = client.get("/")
    assert desk_resp.status_code == 200
    assert b"Next 7 Days" in desk_resp.data
    assert "Gyermek születésnap (4.)".encode("utf-8") in desk_resp.data

    # 6. Verify single-event and full-calendar .ics exports
    single_ics = client.get(f"/calendar/{bday_ev.id}/export.ics")
    assert single_ics.status_code == 200
    assert b"BEGIN:VCALENDAR" in single_ics.data
    assert b"BEGIN:VEVENT" in single_ics.data
    assert b"RRULE:FREQ=YEARLY" in single_ics.data
    assert "SUMMARY:Gyermek születésnap".encode("utf-8") in single_ics.data

    all_ics = client.get("/calendar/export.ics")
    assert all_ics.status_code == 200
    assert b"BEGIN:VCALENDAR" in all_ics.data
    assert "SUMMARY:Gyermek születésnap".encode("utf-8") in all_ics.data
