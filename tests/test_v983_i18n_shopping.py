"""Integration tests for v9.8.3: EN/HU localization across Shopping Lists, Stores & Aisle Routing, Unified Item Catalog, and Shopping route flashes."""
from app.cli import ensure_currencies_and_countries, ensure_default_apps, ensure_default_units
from app.extensions import db
from app.models.shopping import ShoppingList
from app.models.user import User


def test_v983_shopping_pages_and_flashes_localized_en_and_hu(client, app):
    """Verify /shopping, /shopping/catalog, /shopping/lists render cleanly in EN by default and switch to HU."""
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="v983_admin", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    slist = ShoppingList(name="Heti Bevásárlás", status="ACTIVE")
    db.session.add_all([admin, slist])
    db.session.commit()

    client.post("/login", data={"username": "v983_admin", "password": "pass123"})

    # 1. Default EN mode — clean English headings (no stray Hungarian labels)
    stores_en = client.get("/shopping/").data.decode("utf-8")
    assert "Stores &amp; Aisle Routing" in stores_en
    assert "New Store" in stores_en

    cat_en = client.get("/shopping/catalog").data.decode("utf-8")
    assert "Unified Item Catalog" in cat_en
    assert "Track Expiration Date" in cat_en
    assert "Lejárati idő kezelt" not in cat_en

    lists_en = client.get(f"/shopping/lists?list_id={slist.id}").data.decode("utf-8")
    assert "Where am I? (Store Filter &amp; Route)" in lists_en
    assert "1. Inventory Putaway" in lists_en
    assert "Raktári elhelyezés" not in lists_en

    # 2. Switch user language to Hungarian ("hu")
    client.post("/settings", data={"language": "hu"}, follow_redirects=True)

    stores_hu = client.get("/shopping/").data.decode("utf-8")
    assert "Boltok és sorrend" in stores_hu
    assert "Új bolt" in stores_hu

    cat_hu = client.get("/shopping/catalog").data.decode("utf-8")
    assert "Egységes cikktörzs" in cat_hu
    assert "Lejárati idő kezelése" in cat_hu

    lists_hu = client.get(f"/shopping/lists?list_id={slist.id}").data.decode("utf-8")
    assert "Hol vagyok? (Bolti szűrő és útvonal)" in lists_hu
    assert "1. Raktári elhelyezés" in lists_hu

    # Localized flash when creating a new shopping list in Hungarian mode
    new_list_hu = client.post(
        "/shopping/lists/add",
        data={"name": "Hétvégi lista"},
        follow_redirects=True,
    ).data.decode("utf-8")
    assert "bevásárlólista létrehozva." in new_list_hu
