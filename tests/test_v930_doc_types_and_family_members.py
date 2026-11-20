"""Integration tests for v9.3.0 Document Types in Master Data Hub and Family Member Searchable Select (+) on Documents."""
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.document import DocumentRecord, DocumentType
from app.models.user import User


def test_v930_document_types_master_data_and_family_member_assignment(client, app):
    """Verify DocumentType CRUD in Master Data Hub and creating/assigning a non-login family member on Documents."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v930_admin", display_name="Csabi (Head)", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "v930_admin", "password": "pass123"})

    # 1. Master Data Hub lists Document Types and supports CRUD + Toggle
    hub_resp = client.get("/master-data/")
    assert hub_resp.status_code == 200
    assert b"Document Types" in hub_resp.data

    save_resp = client.post(
        "/master-data/document-types/save",
        data={
            "name": "TAJ kártya",
            "icon_class": "bi-heart-pulse-fill",
            "color_code": "#dc3545",
            "default_alert_days": "45",
        },
        follow_redirects=True,
    )
    assert save_resp.status_code == 200
    assert b"TAJ k" in save_resp.data

    dt = db.session.scalar(db.select(DocumentType).filter_by(name="TAJ kártya"))
    assert dt is not None
    assert dt.default_alert_days == 45

    # Toggle inactive & back to active
    client.post(f"/master-data/document-types/{dt.id}/toggle", follow_redirects=True)
    db.session.refresh(dt)
    assert dt.is_active is False
    client.post(f"/master-data/document-types/{dt.id}/toggle", follow_redirects=True)
    db.session.refresh(dt)
    assert dt.is_active is True

    # 2. Quick-create a Family Member (e.g. child without login) via Searchable Select '+'
    fm_resp = client.post(
        "/master-data/quick-create",
        json={"entity_type": "family_member", "name": "Kicsi Gyerek"},
    )
    assert fm_resp.status_code == 200
    child_id = fm_resp.get_json()["id"]
    child_user = db.session.get(User, child_id)
    assert child_user is not None
    assert child_user.display_name == "Kicsi Gyerek"
    assert child_user.is_active is False  # Non-login family member profile

    # 3. Create a Document assigned to the child (Family Member), then verify it on detail page & edit it
    add_doc_resp = client.post(
        "/documents/add",
        data={
            "title": "Gyermek TAJ kártya",
            "doc_type_id": str(dt.id),
            "owner_id": str(child_id),
            "document_number": "123-456-789",
        },
        follow_redirects=True,
    )
    assert add_doc_resp.status_code == 200
    assert b"Kicsi Gyerek" in add_doc_resp.data
    assert b"doc_edit_owner_container" in add_doc_resp.data
    assert b"doc_edit_type_container" in add_doc_resp.data

    doc = db.session.scalar(db.select(DocumentRecord).filter_by(document_number="123-456-789"))
    assert doc is not None
    assert doc.owner_id == child_id

    # 4. Edit document owner back to Head of Family (admin) and verify update
    edit_resp = client.post(
        f"/documents/{doc.id}/edit",
        data={
            "title": "Gyermek TAJ kártya (frissítve)",
            "doc_type_id": str(dt.id),
            "owner_id": str(admin.id),
            "document_number": "123-456-789",
            "status": "ACTIVE",
        },
        follow_redirects=True,
    )
    assert edit_resp.status_code == 200
    db.session.refresh(doc)
    assert doc.owner_id == admin.id
