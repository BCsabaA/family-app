"""Integration tests for v9.5.1: Finance Quick Entry Payee & date range filter, Inbox Task Assignee list, and full 30-day Calendar Agenda."""
from datetime import date, timedelta
from decimal import Decimal
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.finance import Payee, Transaction, Wallet
from app.models.task import TaskItem
from app.models.user import User


def test_v951_finance_quick_payee_date_filter_inbox_assignee_and_empty_agenda_days(client, app):
    """Verify Quick Entry Payee, transactions date_from/date_to filter, Inbox assignee dropdown, and empty days in Agenda view."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v951_admin", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    wallet = Wallet(name="OTP Wallet", owner=admin, currency_code="HUF", initial_balance=Decimal("100000.00"))
    payee = Payee(name="Lidl", category_type="MERCHANT", is_active=True)
    db.session.add_all([admin, wallet, payee])
    db.session.flush()

    admin.default_wallet_id = wallet.id
    admin.default_payee_id = payee.id

    # Seed two transactions on different dates
    t_old = Transaction(
        transaction_type="EXPENSE",
        source_wallet_id=wallet.id,
        payee_id=payee.id,
        total_amount=Decimal("2500.00"),
        currency_code="HUF",
        transaction_date=date(2026, 10, 5),
        description="October Purchase",
    )
    t_new = Transaction(
        transaction_type="EXPENSE",
        source_wallet_id=wallet.id,
        payee_id=payee.id,
        total_amount=Decimal("4200.00"),
        currency_code="HUF",
        transaction_date=date(2026, 11, 20),
        description="November Purchase",
    )
    # Seed an Inbox task (no project) assigned to admin
    inbox_task = TaskItem(
        title="Megújítás: Forgalmi",
        status="TODO",
        priority="HIGH",
        creator_id=admin.id,
        assignee_id=admin.id,
    )
    db.session.add_all([t_old, t_new, inbox_task])
    db.session.commit()

    client.post("/login", data={"username": "v951_admin", "password": "pass123"})

    # 1. Finance Transactions: Quick Entry Payee Searchable Select + date_from/date_to filter
    fin_resp = client.get("/finance/transactions?date_from=2026-11-01&date_to=2026-11-30")
    assert fin_resp.status_code == 200
    assert b"fin_quick_payee_container" in fin_resp.data
    assert b"November Purchase" in fin_resp.data
    assert b"October Purchase" not in fin_resp.data

    # 2. Evening Review (/inbox): Assignee dropdown lists users and selects the assigned user
    inbox_resp = client.get("/inbox")
    assert inbox_resp.status_code == 200
    i_html = inbox_resp.data.decode("utf-8")
    assert f'<option value="{admin.id}" selected>Csabi</option>' in i_html

    # 3. Calendar Agenda View: Empty days (no events) still render with date and + Add button
    agenda_resp = client.get("/calendar/?view=agenda")
    assert agenda_resp.status_code == 200
    a_html = agenda_resp.data.decode("utf-8")
    today = date.today()
    day_plus_5 = (today + timedelta(days=5)).isoformat()
    assert day_plus_5 in a_html
    assert f"openAddEventModal('{day_plus_5}')" in a_html
