"""Integration tests for v9.8.7: EN/HU localization across Admin & Settings, Documentation Hub, and Master Data Hub overview."""
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.user import User


def test_v987_admin_docs_and_master_data_hub_localized_en_and_hu(client, app):
    """Verify /admin, /docs, and /master-data render cleanly in EN by default and switch completely to HU."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v987_admin", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "v987_admin", "password": "pass123"})

    # 1. Default English mode
    admin_en = client.get("/admin/").data.decode("utf-8")
    assert "Admin &amp; Settings" in admin_en
    assert "Inventory &amp; Expiration Settings" in admin_en
    assert "Save Permission Matrix" in admin_en

    docs_en = client.get("/docs/").data.decode("utf-8")
    assert "System Documentation" in docs_en
    assert "Documents" in docs_en

    hub_en = client.get("/master-data/").data.decode("utf-8")
    assert "Master Data Hub" in hub_en
    assert "1. Finance Master Data" in hub_en
    assert "4. Cross-Functional Master Data" in hub_en

    # 2. Switch user language to Hungarian ("hu")
    client.post("/settings", data={"language": "hu"}, follow_redirects=True)

    admin_hu = client.get("/admin/").data.decode("utf-8")
    assert "Admin és beállítások" in admin_hu
    assert "Készlet- és lejárati beállítások" in admin_hu
    assert "Jogosultsági mátrix mentése" in admin_hu

    docs_hu = client.get("/docs/").data.decode("utf-8")
    assert "Rendszerdokumentáció" in docs_hu
    assert "Dokumentumok" in docs_hu

    hub_hu = client.get("/master-data/").data.decode("utf-8")
    assert "Törzsadat központ" in hub_hu
    assert "1. Pénzügyi törzsadatok" in hub_hu
    assert "4. Átívelő törzsadatok" in hub_hu

    # Localized flash on updating global expiration alert days in Hungarian mode
    set_hu = client.post(
        "/admin/settings/inventory",
        data={"expiry_alert_days": "21"},
        follow_redirects=True,
    ).data.decode("utf-8")
    assert "21 napra frissítve." in set_hu
