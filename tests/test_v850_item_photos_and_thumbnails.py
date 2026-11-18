"""Integration tests for v8.5.0 Catalog Item Photo Upload and Shopping List Thumbnail Lightbox Preview."""
import io
from decimal import Decimal
from app.cli import ensure_currencies_and_countries, ensure_default_apps, ensure_default_units
from app.extensions import db
from app.models.inventory import InventoryItem, InventoryUnit
from app.models.shopping import ShoppingList, ShoppingListItem
from app.models.user import User


def test_v850_catalog_item_direct_photo_upload_and_shopping_list_thumbnail_modal(client, app, tmp_path):
    """Verify creating/editing a catalog item with a photo renders clickable thumbnails and lightbox modal on shopping lists."""
    app.config["ATTACHMENTS_STORAGE_DIR"] = str(tmp_path / "v850_attachments")
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="v850_admin", display_name="v8.5 Admin", is_admin=True)
    admin.set_password("pass123")
    slist = ShoppingList(name="Grocery Photo List", status="ACTIVE")
    db.session.add_all([admin, slist])
    db.session.commit()

    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))

    client.post("/login", data={"username": "v850_admin", "password": "pass123"})

    # 1. Create a catalog item with a direct product photo upload via /shopping/catalog/add
    png_bytes = b"\x89PNG\r\n\x1a\nFake Product Photo PNG"
    create_resp = client.post(
        "/shopping/catalog/add",
        data={
            "name": "Barilla Spaghetti No.5",
            "unit_id": str(unit_pcs.id),
            "is_stocked": "1",
            "photo": (io.BytesIO(png_bytes), "barilla_spaghetti.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert create_resp.status_code == 200
    assert b"item-thumbnail-btn" in create_resp.data
    assert b"itemImageLightboxModal" in create_resp.data

    item = db.session.scalar(db.select(InventoryItem).filter_by(name="Barilla Spaghetti No.5"))
    assert item is not None

    # 2. Add the item to the shopping list and verify thumbnail + lightbox modal on /shopping/lists
    line = ShoppingListItem(
        list_id=slist.id,
        item_id=item.id,
        planned_quantity=Decimal("3"),
        status="NEEDED",
    )
    db.session.add(line)
    db.session.commit()

    list_resp = client.get(f"/shopping/lists?list_id={slist.id}")
    assert list_resp.status_code == 200
    assert b"item-thumbnail-btn" in list_resp.data
    assert b"openItemImagePreviewModal" in list_resp.data
    assert b"itemImageLightboxModal" in list_resp.data

    # 3. Verify thumbnail also renders on /master-data/items
    md_resp = client.get("/master-data/items")
    assert md_resp.status_code == 200
    assert b"item-thumbnail-btn" in md_resp.data
