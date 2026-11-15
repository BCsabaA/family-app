"""Integration tests for Shopping & Geo Master Data pages: Stores, Countries, Currencies (v7.3.0)."""
from datetime import date
from app.cli import ensure_default_apps
from app.extensions import db
from app.models.finance import Payee
from app.models.shopping import Country, Currency, Store
from app.models.user import User


def test_master_data_stores_countries_and_currencies_crud_filter_and_deactivate(client, app):
    """Verify Currencies, Countries, and Stores master data management, Payee sync, and audit filters."""
    ensure_default_apps()
    admin = User(username="geo_md_admin", display_name="Geo MD Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "geo_md_admin", "password": "pass123"})
    today_str = date.today().isoformat()

    # 1. Create, Edit, Filter, and Toggle Currency (/master-data/currencies)
    client.post(
        "/master-data/currencies/save",
        data={"code": "EUR", "name": "Euro", "symbol": "€"},
    )
    cur = db.session.get(Currency, "EUR")
    assert cur is not None
    assert cur.created_by_id == admin.id

    cur_resp = client.get(
        f"/master-data/currencies?q=Euro&status=active&created_by_id={admin.id}&created_from={today_str}"
    )
    assert cur_resp.status_code == 200
    assert b"Euro" in cur_resp.data

    # 2. Create, Edit, Filter, and Toggle Country (/master-data/countries)
    client.post(
        "/master-data/countries/save",
        data={"code": "HR", "name": "Croatia", "default_currency_code": "EUR", "flag_emoji": "🇭🇷"},
    )
    country = db.session.get(Country, "HR")
    assert country is not None
    assert country.default_currency_code == "EUR"
    assert country.created_by_id == admin.id

    cn_resp = client.get(
        f"/master-data/countries?q=Croat&default_currency_code=EUR&created_by_id={admin.id}"
    )
    assert cn_resp.status_code == 200
    assert b"Croatia" in cn_resp.data

    # 3. Create Store (/master-data/stores) with inline tags & automatic Payee sync
    client.post(
        "/master-data/stores/save",
        data={
            "code": "PLODINE-HR",
            "name": "Plodine Medulin",
            "country_code": "HR",
            "currency_code": "EUR",
            "city_or_address": "Medulin",
            "inline_tags": "nyaralás, horvátország",
        },
    )
    store = db.session.scalar(db.select(Store).filter_by(code="PLODINE-HR"))
    assert store is not None
    assert store.created_by_id == admin.id
    assert len(store.tags) == 2

    # Verify Payee was automatically created and linked
    linked_payee = db.session.scalar(db.select(Payee).filter_by(store_id=store.id))
    assert linked_payee is not None
    assert linked_payee.name == "Plodine Medulin"

    # Filter stores by country, currency, tag, and creator
    st_resp = client.get(
        f"/master-data/stores?q=Plodine&country_code=HR&currency_code=EUR&tag=nyaralas&created_by_id={admin.id}"
    )
    assert st_resp.status_code == 200
    assert b"Plodine Medulin" in st_resp.data

    # 4. Deactivate Store, Country, and Currency
    client.post(f"/master-data/stores/{store.id}/toggle")
    client.post("/master-data/countries/HR/toggle")
    client.post("/master-data/currencies/EUR/toggle")

    db.session.refresh(store)
    db.session.refresh(country)
    db.session.refresh(cur)

    assert store.is_active is False
    assert country.is_active is False
    assert cur.is_active is False