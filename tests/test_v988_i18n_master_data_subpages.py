"""Integration tests for v9.8.8: EN/HU localization across all 15 Master Data Hub sub-pages and route flashes."""
from app.cli import ensure_currencies_and_countries, ensure_default_apps, ensure_default_units
from app.extensions import db
from app.models.finance import Payee
from app.models.user import User


MASTER_DATA_SUBPAGES = [
    ("/master-data/payees", "Payees / Partners Master Data", "Partnerek / Eladók törzsadatok"),
    ("/master-data/wallets", "Wallets / Pockets Master Data", "Pénztárcák / Zsebek törzsadatok"),
    ("/master-data/finance-categories", "Finance Categories Master Data", "Pénzügyi kategóriák törzsadatok"),
    ("/master-data/items", "Catalog Items Master Data", "Cikktörzs törzsadatok"),
    ("/master-data/inventory-categories", "Inventory Categories Master Data", "Készletkategóriák törzsadatok"),
    ("/master-data/locations", "Storage Locations Master Data", "Tárolási helyszínek törzsadatok"),
    ("/master-data/bins", "Storage Bins / Shelves Master Data", "Polcok / Tárolóhelyek törzsadatok"),
    ("/master-data/units", "Units of Measure Master Data", "Mértékegységek törzsadatok"),
    ("/master-data/stores", "Stores Master Data", "Boltok törzsadatok"),
    ("/master-data/countries", "Countries Master Data", "Országok törzsadatok"),
    ("/master-data/currencies", "Currencies Master Data", "Pénznemek törzsadatok"),
    ("/master-data/projects", "Projects Master Data", "Projektek törzsadatok"),
    ("/master-data/tags", "Global Tags Master Data", "Globális címkék törzsadatok"),
    ("/master-data/document-types", "Document Types Master Data", "Irattípusok törzsadatok"),
    ("/master-data/calendar-categories", "Calendar Categories Master Data", "Naptárkategóriák törzsadatok"),
]


def test_v988_all_15_master_data_subpages_and_flashes_localized_en_and_hu(client, app):
    """Verify all 15 Master Data Hub sub-pages render cleanly in EN by default, switch cleanly to HU, and localize flashes."""
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="v988_admin", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "v988_admin", "password": "pass123"})

    # 1. Default English mode — verify all 15 sub-pages & no stray Hungarian strings
    for url, en_heading, _hu_heading in MASTER_DATA_SUBPAGES:
        resp = client.get(url)
        assert resp.status_code == 200, f"EN failed on {url}"
        html = resp.data.decode("utf-8")
        assert en_heading in html, f"Missing EN heading on {url}"
        assert "Lejárati idő kezelt" not in html
        assert "Lakásbiztosítás" not in html
        assert "diszkont, élelmiszer" not in html

    # 2. Switch user language to Hungarian ("hu")
    client.post("/settings", data={"language": "hu"}, follow_redirects=True)

    for url, _en_heading, hu_heading in MASTER_DATA_SUBPAGES:
        resp = client.get(url)
        assert resp.status_code == 200, f"HU failed on {url}"
        html = resp.data.decode("utf-8")
        assert hu_heading in html, f"Missing HU heading on {url}"
        assert "Szűrés" in html or "bi-funnel-fill" in html

    # 3. Verify localized Hungarian flash messages on save & toggle
    create_resp = client.post(
        "/master-data/payees/save",
        data={"name": "Teszt Partner", "category_type": "MERCHANT"},
        follow_redirects=True,
    )
    assert create_resp.status_code == 200
    assert "partner létrehozva." in create_resp.data.decode("utf-8")

    payee = db.session.scalar(db.select(Payee).filter_by(name="Teszt Partner"))
    assert payee is not None

    toggle_resp = client.post(
        f"/master-data/payees/{payee.id}/toggle",
        follow_redirects=True,
    )
    assert toggle_resp.status_code == 200
    assert "partner inaktiválva." in toggle_resp.data.decode("utf-8")
