"""Integration tests for v8.3.0 Store Aisle Checkbox Wizard, Copy from Store, Geo Defaults, and Dropdown Z-Index Elevation."""
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.inventory import InventoryCategory
from app.models.shopping import Store
from app.models.user import User


def test_v830_user_geo_defaults_and_store_aisle_checkbox_sequence_wizard(client, app):
    """Verify user default country/currency, ordered checkbox aisle saving, renumbering, and copy-from-store UI."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v830_admin", display_name="v8.3 Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)

    cat_bakery = InventoryCategory(name="Bakery", color_code="#ffc107", is_active=True)
    cat_dairy = InventoryCategory(name="Dairy", color_code="#0dcaf0", is_active=True)
    cat_produce = InventoryCategory(name="Produce", color_code="#198754", is_active=True)
    db.session.add_all([cat_bakery, cat_dairy, cat_produce])
    db.session.commit()

    client.post("/login", data={"username": "v830_admin", "password": "pass123"})

    # 1. Update user default country and currency in /settings
    pref_resp = client.post(
        "/settings",
        data={
            "default_country_code": "RO",
            "default_currency_code": "RON",
        },
        follow_redirects=True,
    )
    assert pref_resp.status_code == 200
    db.session.refresh(admin)
    assert admin.default_country_code == "RO"
    assert admin.default_currency_code == "RON"

    # 2. Create Store A and Store B (verifying fallback to user's default country/currency)
    client.post("/shopping/stores/add", data={"code": "LIDL-ORADEA", "name": "Lidl Oradea"}, follow_redirects=True)
    client.post("/shopping/stores/add", data={"code": "KAUF-ORADEA", "name": "Kaufland Oradea"}, follow_redirects=True)

    store_a = db.session.scalar(db.select(Store).filter_by(code="LIDL-ORADEA"))
    store_b = db.session.scalar(db.select(Store).filter_by(code="KAUF-ORADEA"))
    assert store_a is not None and store_b is not None
    assert store_a.country_code == "RO"
    assert store_a.currency_code == "RON"

    # 3. Save ordered checkbox sequence for Store A: Produce (#1) -> Bakery (#2) -> Dairy (#3)
    seq_resp = client.post(
        f"/shopping/stores/{store_a.id}/aisle/save",
        data={"ordered_category_ids": f"{cat_produce.id},{cat_bakery.id},{cat_dairy.id}"},
        follow_redirects=True,
    )
    assert seq_resp.status_code == 200
    db.session.refresh(store_a)
    mapped_a = [(sc.category.name, sc.aisle_order) for sc in store_a.store_categories]
    assert mapped_a == [("Produce", 1), ("Bakery", 2), ("Dairy", 3)]

    # 4. Uncheck middle category (Bakery) -> verify automatic renumbering: Produce (#1), Dairy (#2)
    re_resp = client.post(
        f"/shopping/stores/{store_a.id}/aisle/save",
        data={"ordered_category_ids": f"{cat_produce.id},{cat_dairy.id}"},
        follow_redirects=True,
    )
    assert re_resp.status_code == 200
    db.session.refresh(store_a)
    mapped_a_after = [(sc.category.name, sc.aisle_order) for sc in store_a.store_categories]
    assert mapped_a_after == [("Produce", 1), ("Dairy", 2)]

    # 5. Verify /shopping/ renders the Copy from Store selector and Searchable Select elevation CSS
    desk_resp = client.get("/")
    assert b"searchable-select-elevated" in desk_resp.data

    stores_page = client.get("/shopping/")
    assert stores_page.status_code == 200
    assert f'id="copySourceStore-{store_b.id}"'.encode() in stores_page.data
    assert f'value="{cat_produce.id},{cat_dairy.id}"'.encode() in stores_page.data
