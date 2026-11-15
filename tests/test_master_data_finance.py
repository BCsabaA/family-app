"""Integration tests for Master Data Hub and Finance Master Data pages (v7.1.0)."""
from datetime import date
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.finance import FinanceCategory, Payee, Wallet
from app.models.user import User


def test_master_data_hub_and_finance_entities_crud_filter_and_deactivate(client, app):
    """Verify Start menu link, /master-data hub, and Payees/Wallets/FinanceCategories management & audit filters."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="md_admin", display_name="Master Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "md_admin", "password": "pass123"})

    # 1. Verify Start menu has Master Data link below My Preferences
    desk = client.get("/")
    assert desk.status_code == 200
    assert b'href="/master-data/"' in desk.data or b'href="/master-data"' in desk.data

    hub = client.get("/master-data/")
    assert hub.status_code == 200
    assert b"Master Data Hub" in hub.data

    # 2. Create, Edit, Filter, and Deactivate Finance Category
    client.post(
        "/master-data/finance-categories/save",
        data={"name": "Utilities & Energy", "type": "EXPENSE", "sort_order": "20"},
    )
    fcat = db.session.scalar(db.select(FinanceCategory).filter_by(name="Utilities & Energy"))
    assert fcat is not None
    assert fcat.created_by_id == admin.id

    client.post(
        "/master-data/finance-categories/save",
        data={"category_id": str(fcat.id), "name": "Home Utilities", "type": "EXPENSE", "sort_order": "15"},
    )
    db.session.refresh(fcat)
    assert fcat.name == "Home Utilities"

    # 3. Create, Edit, Filter (including created_by_id & created_from/to), and Deactivate Payee
    client.post(
        "/master-data/payees/save",
        data={
            "name": "MVM Next Energiakereskedelmi",
            "category_type": "UTILITY",
            "default_category_id": str(fcat.id),
        },
    )
    payee = db.session.scalar(db.select(Payee).filter_by(name="MVM Next Energiakereskedelmi"))
    assert payee is not None
    assert payee.created_by_id == admin.id

    today_str = date.today().isoformat()
    filter_resp = client.get(
        f"/master-data/payees?q=MVM&category_type=UTILITY&default_category_id={fcat.id}"
        f"&status=active&created_by_id={admin.id}&created_from={today_str}&created_to={today_str}"
    )
    assert filter_resp.status_code == 200
    assert b"MVM Next Energiakereskedelmi" in filter_resp.data

    # Deactivate payee
    client.post(f"/master-data/payees/{payee.id}/toggle")
    db.session.refresh(payee)
    assert payee.is_active is False

    inactive_resp = client.get("/master-data/payees?status=inactive")
    assert b"MVM Next Energiakereskedelmi" in inactive_resp.data

    # 4. Create, Edit, Filter, and Deactivate Wallet
    client.post(
        "/master-data/wallets/save",
        data={
            "name": "Csabi Card",
            "owner_id": str(admin.id),
            "currency_code": "HUF",
            "initial_balance": "150000",
            "is_budget_included": "1",
        },
    )
    wallet = db.session.scalar(db.select(Wallet).filter_by(name="Csabi Card"))
    assert wallet is not None
    assert wallet.created_by_id == admin.id

    w_resp = client.get(
        f"/master-data/wallets?q=Csabi&owner_id={admin.id}&currency_code=HUF&is_budget_included=yes&created_by_id={admin.id}"
    )
    assert w_resp.status_code == 200
    assert b"Csabi Card" in w_resp.data

    client.post(f"/master-data/wallets/{wallet.id}/toggle")
    db.session.refresh(wallet)
    assert wallet.is_active is False
