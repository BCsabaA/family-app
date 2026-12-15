"""Regression tests for v10.7.1: Mobile compact taskbar classes and missing document file indicator."""
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.document import DocumentFile, DocumentRecord, DocumentType
from app.models.user import User
from app.services.document_service import ensure_default_document_types


def test_v1071_mobile_taskbar_compact_classes_and_missing_document_file_badge(client, app):
    """Verify active app label hides on xs screens, weather city hides below md, and missing doc files display warning badge."""
    ensure_default_apps()
    ensure_currencies_and_countries()
    ensure_default_document_types()

    admin = User(username="v1071_adm", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.flush()

    doc_type = db.session.scalar(db.select(DocumentType))
    doc = DocumentRecord(title="Teszt Irat", doc_type_id=doc_type.id, owner_id=admin.id, status="ACTIVE")
    db.session.add(doc)
    db.session.flush()

    # DB file record with no physical file on disk
    orphan_file = DocumentFile(
        document_id=doc.id,
        file_kind="SCAN",
        stored_filename="20261214_000000_dead.pdf",
        original_filename="teszt.pdf",
        mime_type="application/pdf",
        file_size=1234,
        uploaded_by_id=admin.id,
    )
    db.session.add(orphan_file)
    db.session.commit()

    client.post("/login", data={"username": "v1071_adm", "password": "pass123"})

    resp = client.get(f"/documents/{doc.id}")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")

    # Mobile taskbar compact classes
    assert 'id="taskbarActiveAppBtn"' in html
    assert '<span class="d-none d-sm-inline">Documents Vault</span>' in html
    assert 'id="taskbarWeatherCity" class="small opacity-75 text-truncate d-none d-md-inline"' in html

    # Missing file warning badge on detail page & 404 on view/download
    assert "Missing on disk" in html
    assert client.get(f"/documents/files/{orphan_file.id}/view").status_code == 404
    assert client.get(f"/documents/files/{orphan_file.id}/download").status_code == 404
