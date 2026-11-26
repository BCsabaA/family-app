"""Integration tests for v9.8.1: EN/HU localization of Desktop, Quick Command Center, Finance Pulse widget, Evening Review / Inbox, and Searchable Select."""
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.user import User


def test_v981_desktop_and_inbox_localization_en_and_hu(client, app):
    """Verify Desktop (QCC, Finance Pulse, 7-day calendar widget) and /inbox render cleanly in EN by default and switch to HU."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    user = User(username="v981_user", display_name="Csabi", is_admin=True)
    user.set_password("pass123")
    db.session.add(user)
    db.session.commit()

    client.post("/login", data={"username": "v981_user", "password": "pass123"})

    # 1. Default English mode — Desktop & Inbox have clean English strings (no stray Hungarian)
    desk_en = client.get("/").data.decode("utf-8")
    assert "Quick Command Center" in desk_en
    assert "Liquid Cash Balance" in desk_en
    assert "Monthly Budget" in desk_en
    assert "Next 7 Days — Family Calendar" in desk_en
    assert "— None / Default —" in desk_en
    assert "Likvid Kassza" not in desk_en

    inbox_en = client.get("/inbox").data.decode("utf-8")
    assert "Evening Review &amp; Pending Inbox" in inbox_en
    assert "1. Pending Finance Transactions" in inbox_en
    assert "6. Stock Missing Expiration Date" in inbox_en
    assert "7. Expired Stock Batches" in inbox_en

    # 2. Switch user language to Hungarian ("hu")
    client.post("/settings", data={"language": "hu"}, follow_redirects=True)

    desk_hu = client.get("/").data.decode("utf-8")
    assert "Gyors vezérlőközpont" in desk_hu
    assert "Likvid kasszaállapot" in desk_hu
    assert "Havi keret" in desk_hu
    assert "Következő 7 nap — Családi Naptár" in desk_hu
    assert "— Nincs / Alapértelmezett —" in desk_hu

    inbox_hu = client.get("/inbox").data.decode("utf-8")
    assert "Esti átnézés és függő beérkezők" in inbox_hu
    assert "1. Jóváhagyásra váró pénzügyi tételek" in inbox_hu
    assert "6. Lejárati idő nélküli készletek" in inbox_hu
    assert "7. Lejárt készletek" in inbox_hu

    # Verify localized flash message on theme update
    theme_resp = client.post("/theme", data={"desktop_theme": "ocean-blue"}, follow_redirects=True)
    assert "Asztali téma módosítva" in theme_resp.data.decode("utf-8")
