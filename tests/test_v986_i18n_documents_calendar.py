"""Integration tests for v9.8.6: EN/HU localization across Documents Vault and Family Calendar (UI, timeline layers, weekdays, and route flashes)."""
from datetime import date
from decimal import Decimal
from app.cli import ensure_currencies_and_countries, ensure_default_apps, ensure_default_units
from app.extensions import db
from app.models.document import DocumentRecord, DocumentType
from app.models.inventory import InventoryBatch, InventoryBin, InventoryItem, InventoryLocation, InventoryUnit
from app.models.user import User


def test_v986_documents_and_calendar_localized_en_and_hu(client, app):
    """Verify Documents Vault and Family Calendar render cleanly in EN by default and switch completely to HU."""
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="v986_admin", display_name="Csabi", is_admin=True, week_start_day=6)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.flush()

    today = date.today()
    doc_type = db.session.scalar(db.select(DocumentType))
    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))
    loc = InventoryLocation(code="PANTRY86", name="Pantry")
    bin_obj = InventoryBin(location=loc, name="Shelf 1")
    item = InventoryItem(name="Yogurt", unit_id=unit_pcs.id, is_stocked=True, is_active=True)
    db.session.add_all([loc, bin_obj, item])
    db.session.flush()

    doc = DocumentRecord(
        title="Passport Csabi",
        doc_type_id=doc_type.id,
        owner_id=admin.id,
        valid_until=today,
        status="ACTIVE",
    )
    batch = InventoryBatch(item_id=item.id, bin_id=bin_obj.id, quantity=Decimal("2"), expiration_date=today)
    db.session.add_all([doc, batch])
    db.session.commit()

    client.post("/login", data={"username": "v986_admin", "password": "pass123"})

    # 1. Default EN mode — Documents Vault & Detail
    docs_en = client.get("/documents/").data.decode("utf-8")
    assert "Documents Vault" in docs_en
    assert "(Iratok)" not in docs_en
    assert "New Document" in docs_en

    detail_en = client.get(f"/documents/{doc.id}").data.decode("utf-8")
    assert "1. Official Scans (PDF / Images)" in detail_en
    assert "Renewal: Passport Csabi" in detail_en
    assert "Megújítás:" not in detail_en

    # 2. Default EN mode — Calendar (Month & Agenda)
    cal_url = (
        f"/calendar/?year={today.year}&month={today.month}&view=month&layers_submitted=1"
        "&layer=events&layer=tasks&layer=documents&layer=finance&layer=inventory"
    )
    cal_en = client.get(cal_url).data.decode("utf-8")
    assert "Family Calendar" in cal_en
    assert "(Naptár)" not in cal_en
    assert "Expires: Passport Csabi" in cal_en
    assert "Best before: Yogurt" in cal_en
    header_en = cal_en[cal_en.index("cal-grid mb-2"):cal_en.index("cal-grid mb-2") + 300]
    assert header_en.index(">Sun<") < header_en.index(">Mon<")

    # 3. Switch user language to Hungarian ("hu")
    client.post("/settings", data={"language": "hu"}, follow_redirects=True)

    docs_hu = client.get("/documents/").data.decode("utf-8")
    assert "Iratok" in docs_hu
    assert "Új irat" in docs_hu

    detail_hu = client.get(f"/documents/{doc.id}").data.decode("utf-8")
    assert "1. Hivatalos szkennek (PDF / Képek)" in detail_hu
    assert "Megújítás: Passport Csabi" in detail_hu

    cal_hu = client.get(cal_url).data.decode("utf-8")
    assert "Családi Naptár" in cal_hu
    assert "Lejár: Passport Csabi" in cal_hu
    assert "Szavatosság: Yogurt" in cal_hu
    header_hu = cal_hu[cal_hu.index("cal-grid mb-2"):cal_hu.index("cal-grid mb-2") + 300]
    assert header_hu.index(">V<") < header_hu.index(">H<")

    # Verify localized flash + inline tag creation (regression test for removed resolve_inline_tags bug)
    add_doc_hu = client.post(
        "/documents/add",
        data={
            "title": "Lakásbiztosítás",
            "doc_type_id": str(doc_type.id),
            "owner_id": str(admin.id),
            "inline_tags": "Biztosítás, Fontos",
        },
        follow_redirects=True,
    ).data.decode("utf-8")
    assert "irat létrehozva." in add_doc_hu