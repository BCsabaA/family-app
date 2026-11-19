"""Integration tests for v9.1.0 Documents Vault (Iratok): 2-group uploads, inline scan view vs download-only attachments, and ZIP export."""
import io
import zipfile
from datetime import date, timedelta
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.document import DocumentFile, DocumentRecord, DocumentType
from app.models.user import User


def test_v910_documents_crud_two_file_groups_and_zip_download(client, app, tmp_path):
    """Verify document creation, official scans (viewable) vs helper attachments (download-only), and ZIP bundle export."""
    app.config["DOCUMENTS_STORAGE_DIR"] = str(tmp_path / "v910_docs")
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v910_admin", display_name="v9.1 Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "v910_admin", "password": "pass123"})

    # 1. Quick-create a new DocumentType via Searchable Select '+'
    qt_resp = client.post("/master-data/quick-create", json={"entity_type": "doc_type", "name": "Gépjármű forgalmi"})
    assert qt_resp.status_code == 200
    doc_type_id = qt_resp.get_json()["id"]

    # 2. Create a DocumentRecord with 1 official SCAN (PDF) and 1 helper ATTACHMENT (.docx)
    exp_date = (date.today() + timedelta(days=15)).isoformat()
    add_resp = client.post(
        "/documents/add",
        data={
            "title": "Skoda Forgalmi Engedély",
            "doc_type_id": str(doc_type_id),
            "document_number": "AA-123456",
            "valid_until": exp_date,
            "scan_label_tag": "Előlap",
            "scan_files": (io.BytesIO(b"%PDF-1.4 Fake Scan PDF"), "forgalmi_front.pdf"),
            "attachment_files": (io.BytesIO(b"PK\x03\x04FakeDocxForm"), "megujitasi_urlap.docx"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert add_resp.status_code == 200
    assert b"Skoda Forgalmi" in add_resp.data
    assert b"AA-123456" in add_resp.data
    assert b"megujitasi_urlap.docx" in add_resp.data

    doc = db.session.scalar(db.select(DocumentRecord).filter_by(document_number="AA-123456"))
    assert doc is not None
    assert doc.expiry_state == "EXPIRING_SOON"
    assert len(doc.scans) == 1
    assert len(doc.helper_attachments) == 1

    scan_file = doc.scans[0]
    att_file = doc.helper_attachments[0]

    # 3. SCAN is viewable inline (/view -> 200), ATTACHMENT is strictly download-only (/view -> 403, /download -> 200)
    view_scan = client.get(f"/documents/files/{scan_file.id}/view")
    assert view_scan.status_code == 200
    view_scan.close()

    view_att = client.get(f"/documents/files/{att_file.id}/view")
    assert view_att.status_code == 403

    dl_att = client.get(f"/documents/files/{att_file.id}/download")
    assert dl_att.status_code == 200
    assert dl_att.data == b"PK\x03\x04FakeDocxForm"
    dl_att.close()

    # 4. ZIP download packages both scans and helper attachments
    zip_resp = client.get(f"/documents/{doc.id}/download-zip")
    assert zip_resp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(zip_resp.data), "r") as zf:
        names = zf.namelist()
        assert any(n.startswith("scans/01_El") for n in names)
        assert "attachments/megujitasi_urlap.docx" in names
    zip_resp.close()

    # 5. List view & expiry_state filter work
    list_resp = client.get("/documents/?expiry_state=EXPIRING_SOON")
    assert list_resp.status_code == 200
    assert b"Skoda Forgalmi" in list_resp.data
