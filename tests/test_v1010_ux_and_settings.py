"""Integration tests for v10.1.0: Finance quick date & payee default category sync, smart splits UI, session-status CSRF refresh, settings password change, desktop apps toggle, and taskbar clock."""
from datetime import date
from decimal import Decimal
from app.cli import ensure_currencies_and_countries, ensure_default_apps, ensure_default_units
from app.extensions import db
from app.models.finance import FinanceCategory, Payee, Transaction, Wallet
from app.models.user import User


def test_v1010_quick_transaction_date_and_payee_default_category_fallback(client, app):
    """Quick transaction accepts custom transaction_date and falls back to payee default_category when category_id is omitted."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v1010_fin", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.flush()

    wallet = Wallet(name="OTP HUF", owner_id=admin.id, currency_code="HUF", initial_balance=Decimal("100000"))
    cat_groceries = FinanceCategory(name="Élelmiszer", type="EXPENSE", color_code="#198754")
    cat_other = FinanceCategory(name="Egyéb", type="EXPENSE", color_code="#6c757d")
    db.session.add_all([wallet, cat_groceries, cat_other])
    db.session.flush()

    payee_lidl = Payee(name="Lidl", category_type="MERCHANT", default_category_id=cat_groceries.id)
    db.session.add(payee_lidl)
    db.session.flush()

    admin.default_wallet_id = wallet.id
    admin.default_category_id = cat_other.id
    db.session.commit()

    client.post("/login", data={"username": "v1010_fin", "password": "pass123"})

    # 1. Verify transactions page renders date picker, searchable split categories, and remaining badge
    page = client.get("/finance/transactions")
    assert page.status_code == 200
    html = page.data.decode("utf-8")
    assert 'name="transaction_date"' in html
    assert "fin_quick_category_container" in html
    assert "addSplitRemainingBadge" in html
    assert "add_split_cat_0_container" in html

    # 2. Submit quick transaction with custom date and payee (no explicit category_id -> must pick Lidl's default_category)
    resp = client.post(
        "/finance/transactions/quick-add",
        data={
            "transaction_type": "EXPENSE",
            "transaction_date": "2026-11-15",
            "total_amount": "4500",
            "source_wallet_id": str(wallet.id),
            "payee_id": str(payee_lidl.id),
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    txn = db.session.scalar(db.select(Transaction).order_by(Transaction.id.desc()))
    assert txn is not None
    assert txn.transaction_date == date(2026, 11, 15)
    assert len(txn.splits) == 1
    assert txn.splits[0].category_id == cat_groceries.id


def test_v1010_settings_password_change_desktop_apps_toggle_and_session_status(client, app):
    """Verify /settings password change, show_desktop_apps toggle, /session-status endpoint, and taskbar date/weekday clock."""
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    user = User(username="v1010_user", display_name="Csabi", is_admin=True)
    user.set_password("oldpass123")
    db.session.add(user)
    db.session.commit()

    # Unauthenticated /session-status returns authenticated: False
    anon_status = client.get("/session-status")
    assert anon_status.status_code == 200
    assert anon_status.get_json() == {"authenticated": False}

    # Login
    client.post("/login", data={"username": "v1010_user", "password": "oldpass123"})

    # Authenticated /session-status returns fresh csrf_token
    auth_status = client.get("/session-status")
    assert auth_status.status_code == 200
    payload = auth_status.get_json()
    assert payload["authenticated"] is True
    assert payload.get("csrf_token")

    # Desktop shows Applications section by default + taskbar full/compact clock spans + session banner
    desk_on = client.get("/").data.decode("utf-8")
    assert "Applications &amp; Shared Shortcuts" in desk_on
    assert "taskbarClockFull" in desk_on
    assert "taskbarClockCompact" in desk_on
    assert "sessionExpiredBanner" in desk_on

    # Disable show_desktop_apps in /settings
    settings_resp = client.post(
        "/settings",
        data={"language": "hu", "show_desktop_apps_submitted": "1"},
        follow_redirects=True,
    )
    assert settings_resp.status_code == 200
    settings_html = settings_resp.data.decode("utf-8")
    assert "Fiókbiztonság és jelszó" in settings_html
    assert "Alkalmazás és megosztott parancsikonok megjelenítése az Asztalon" in settings_html

    # Desktop now hides the Applications section, while Start menu still exists
    desk_off = client.get("/").data.decode("utf-8")
    assert "Alkalmazások és megosztott parancsikonok" not in desk_off
    assert "sessionExpiredBanner" in desk_off

    # Change own password from /settings and redirect back to /settings
    pw_resp = client.post(
        "/change-password",
        data={
            "current_password": "oldpass123",
            "new_password": "newpass456",
            "confirm_password": "newpass456",
            "next": "/settings",
        },
        follow_redirects=False,
    )
    assert pw_resp.status_code == 302
    assert pw_resp.headers["Location"].endswith("/settings")

    # Verify new password works on re-login
    client.post("/logout")
    login_new = client.post(
        "/login",
        data={"username": "v1010_user", "password": "newpass456"},
        follow_redirects=True,
    )
    assert login_new.status_code == 200
    assert client.get("/session-status").get_json()["authenticated"] is True
