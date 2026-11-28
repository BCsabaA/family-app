"""Integration tests for v9.9.0 Backup & Restore Manager: selective CSV+ZIP export, dry-run preview, Merge bulk load, Replace full restore with circular FKs & files, Zip-Slip protection, CLI, and EN/HU i18n."""
from decimal import Decimal
import io
from pathlib import Path
import zipfile
from app.cli import ensure_currencies_and_countries, ensure_default_apps, ensure_default_units
from app.extensions import db
from app.models.attachment import Attachment
from app.models.document import DocumentFile, DocumentRecord, DocumentType
from app.models.finance import Wallet
from app.models.inventory import InventoryCategory, InventoryItem, InventoryUnit
from app.models.note import Note
from app.models.user import User
from app.services.attachment_service import get_attachments_storage_dir
from app.services.document_service import get_documents_storage_dir
from app.services.note_service import create_note, get_notes_storage_dir, read_note_body


def _configure_temp_storage(app, tmp_path: Path):
    app.config["ATTACHMENTS_STORAGE_DIR"] = str(tmp_path / "attachments")
    app.config["DOCUMENTS_STORAGE_DIR"] = str(tmp_path / "documents")
    app.config["NOTES_STORAGE_DIR"] = str(tmp_path / "notes")


def test_v990_backup_access_control_export_headers_and_i18n(client, app, tmp_path):
    """Verify admin-only RBAC, EN/HU localization, headers-only template export, and CLI export."""
    _configure_temp_storage(app, tmp_path)
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="v990_admin", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    std = User(username="v990_std", display_name="Standard", is_admin=False)
    std.set_password("pass123")
    db.session.add_all([admin, std])
    db.session.commit()

    # Non-admin blocked
    client.post("/login", data={"username": "v990_std", "password": "pass123"})
    assert client.get("/admin/backups").status_code == 403
    client.post("/logout")

    # Admin EN page
    client.post("/login", data={"username": "v990_admin", "password": "pass123"})
    en_resp = client.get("/admin/backups")
    assert en_resp.status_code == 200
    en_html = en_resp.data.decode("utf-8")
    assert "Backup &amp; Restore Manager" in en_html
    assert "Export Backup Archive (.zip)" in en_html

    # Admin HU page
    client.post("/settings", data={"language": "hu"}, follow_redirects=True)
    hu_html = client.get("/admin/backups").data.decode("utf-8")
    assert "Biztonsági mentés és visszaállítás" in hu_html
    assert "Mentési csomag exportálása (.zip)" in hu_html

    # Export headers-only CSV templates
    tpl_resp = client.post(
        "/admin/backups/export",
        data={"tables": ["inv_categories", "inv_items"], "headers_only": "1"},
    )
    assert tpl_resp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(tpl_resp.data), "r") as zf:
        names = zf.namelist()
        assert "manifest.json" in names
        cat_csv = next(n for n in names if n.endswith("_inv_categories.csv"))
        lines = zf.read(cat_csv).decode("utf-8-sig").splitlines()
        assert len(lines) == 1  # Header row only
        assert ";" in lines[0]
        assert "name" in lines[0]

    # CLI backup-export command
    out_zip = tmp_path / "cli_backup.zip"
    runner = app.test_cli_runner()
    cli_res = runner.invoke(args=["admin", "backup-export", "--output", str(out_zip), "--db-only"])
    assert cli_res.exit_code == 0
    assert out_zip.exists()
    assert zipfile.is_zipfile(out_zip)


def test_v990_bulk_merge_custom_csv_zip_and_zip_slip_protection(client, app, tmp_path):
    """Verify Merge/Upsert bulk loading from a manual ZIP without manifest.json and Zip-Slip rejection."""
    _configure_temp_storage(app, tmp_path)
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="v990_merge", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    existing_cat = InventoryCategory(name="Tejtermék", color_code="#111111")
    db.session.add_all([admin, existing_cat])
    db.session.commit()

    client.post("/login", data={"username": "v990_merge", "password": "pass123"})

    # 1. Malicious Zip-Slip archive is rejected
    bad_buf = io.BytesIO()
    with zipfile.ZipFile(bad_buf, "w") as zf:
        zf.writestr("../evil.txt", "nope")
    bad_buf.seek(0)
    bad_resp = client.post(
        "/admin/backups/import/preview",
        data={"backup_zip": (bad_buf, "evil.zip")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert bad_resp.status_code == 200
    assert "Unsafe path" in bad_resp.data.decode("utf-8")

    # 2. Hand-crafted CSV ZIP (no manifest.json, updates existing Tejtermék by name + inserts Pékáru without ID)
    csv_text = "name;color_code\nTejtermék;#00ff00\nPékáru;#ff9900\n"
    manual_buf = io.BytesIO()
    with zipfile.ZipFile(manual_buf, "w") as zf:
        zf.writestr("inv_categories.csv", csv_text.encode("utf-8-sig"))
    manual_buf.seek(0)

    prev_resp = client.post(
        "/admin/backups/import/preview",
        data={"backup_zip": (manual_buf, "bulk_cats.zip")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert prev_resp.status_code == 200
    prev_html = prev_resp.data.decode("utf-8")
    assert "STEP 2: DRY-RUN PREVIEW" in prev_html
    assert "2 rows" in prev_html

    # Extract staging token from hidden form input
    token_marker = 'name="token" value="'
    start = prev_html.index(token_marker) + len(token_marker)
    token = prev_html[start : start + 32]

    exec_resp = client.post(
        "/admin/backups/import/execute",
        data={"token": token, "mode": "merge", "tables": ["inv_categories"]},
        follow_redirects=True,
    )
    assert exec_resp.status_code == 200
    db.session.expire_all()

    updated = db.session.scalar(db.select(InventoryCategory).filter_by(name="Tejtermék"))
    inserted = db.session.scalar(db.select(InventoryCategory).filter_by(name="Pékáru"))
    assert updated is not None and updated.color_code == "#00ff00"
    assert inserted is not None and inserted.color_code == "#ff9900"


def test_v990_full_roundtrip_replace_restore_with_circular_user_fks_and_files(client, app, tmp_path):
    """Verify full Export -> Wipe DB & Disk -> Replace Restore preserves circular core_users FKs, items, notes, docs, and physical files."""
    _configure_temp_storage(app, tmp_path)
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="v990_full", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.flush()

    wallet = Wallet(name="OTP HUF", owner_id=admin.id, currency_code="HUF", initial_balance=Decimal("50000.00"))
    db.session.add(wallet)
    db.session.flush()

    # Create circular FK link: core_users.default_wallet_id -> fin_wallets.id -> owner_id -> core_users.id
    admin.default_wallet_id = wallet.id

    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))
    cat = InventoryCategory(name="Élelmiszer", color_code="#20c997")
    db.session.add(cat)
    db.session.flush()

    item = InventoryItem(name="Kávé 1kg", category_id=cat.id, unit_id=unit_pcs.id, min_quantity=Decimal("1.00"))
    db.session.add(item)
    db.session.flush()

    # Create physical Attachment file + DB record
    att_dir = get_attachments_storage_dir("inventory_item")
    (att_dir / "coffee_photo.png").write_bytes(b"PNG-COFFEE-BYTES")
    db.session.add(
        Attachment(
            entity_type="inventory_item",
            entity_id=item.id,
            display_name="Coffee Photo",
            original_filename="coffee.png",
            stored_filename="coffee_photo.png",
            mime_type="image/png",
            file_size=16,
            uploaded_by_id=admin.id,
        )
    )

    # Create physical Note .md file + DB record
    note = create_note(title="Bevásárlási tippek", content="Mindig szemes kávét vegyünk!", author_id=admin.id)

    # Create physical Document scan + DB record
    doc_type = db.session.scalar(db.select(DocumentType))
    doc = DocumentRecord(title="Személyi Csabi", doc_type_id=doc_type.id, owner_id=admin.id, status="ACTIVE")
    db.session.add(doc)
    db.session.flush()
    (get_documents_storage_dir() / "scan_001.pdf").write_bytes(b"%PDF-1.4-FAKE")
    db.session.add(
        DocumentFile(
            document_id=doc.id,
            file_kind="SCAN",
            label_tag="Front",
            stored_filename="scan_001.pdf",
            original_filename="id.pdf",
            mime_type="application/pdf",
            file_size=13,
            uploaded_by_id=admin.id,
        )
    )
    db.session.commit()

    saved_wallet_id = wallet.id
    saved_note_filename = note.filename

    client.post("/login", data={"username": "v990_full", "password": "pass123"})

    # 1. Export full backup (tables + all 3 file bundles)
    selected_tables = [
        "core_users",
        "core_currencies",
        "core_countries",
        "core_attachments",
        "inv_units",
        "inv_categories",
        "inv_items",
        "fin_wallets",
        "note_items",
        "doc_types",
        "doc_records",
        "doc_files",
    ]
    exp_resp = client.post(
        "/admin/backups/export",
        data={
            "tables": selected_tables,
            "bundles": ["attachments", "documents", "notes"],
        },
    )
    assert exp_resp.status_code == 200
    zip_bytes = exp_resp.data

    # 2. Mutate / wipe records & delete physical files on disk
    admin.default_wallet_id = None
    db.session.commit()
    db.session.execute(db.delete(DocumentFile))
    db.session.execute(db.delete(DocumentRecord))
    db.session.execute(db.delete(Note))
    db.session.execute(db.delete(Attachment))
    db.session.execute(db.delete(InventoryItem))
    db.session.execute(db.delete(Wallet))
    db.session.commit()

    (att_dir / "coffee_photo.png").unlink()
    (get_documents_storage_dir() / "scan_001.pdf").unlink()
    (get_notes_storage_dir() / saved_note_filename).unlink()

    # 3. Stage preview
    prev_resp = client.post(
        "/admin/backups/import/preview",
        data={"backup_zip": (io.BytesIO(zip_bytes), "full_backup.zip")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert prev_resp.status_code == 200
    prev_html = prev_resp.data.decode("utf-8")
    token_marker = 'name="token" value="'
    start = prev_html.index(token_marker) + len(token_marker)
    token = prev_html[start : start + 32]

    # 4. Replace without core_users safety checkbox is rejected
    reject_resp = client.post(
        "/admin/backups/import/execute",
        data={"token": token, "mode": "replace", "tables": selected_tables},
        follow_redirects=True,
    )
    assert "explicit confirmation" in reject_resp.data.decode("utf-8")

    # 5. Execute full Replace Restore with confirmation
    restore_resp = client.post(
        "/admin/backups/import/execute",
        data={
            "token": token,
            "mode": "replace",
            "tables": selected_tables,
            "bundles": ["attachments", "documents", "notes"],
            "overwrite_files": "1",
            "confirm_replace_users": "1",
        },
        follow_redirects=True,
    )
    assert restore_resp.status_code == 200
    db.session.expire_all()

    # 6. Verify DB records, circular default_wallet_id, and physical files are all restored
    restored_admin = db.session.scalar(db.select(User).filter_by(username="v990_full"))
    assert restored_admin is not None
    assert restored_admin.default_wallet_id == saved_wallet_id

    restored_item = db.session.scalar(db.select(InventoryItem).filter_by(name="Kávé 1kg"))
    assert restored_item is not None

    restored_note = db.session.scalar(db.select(Note).filter_by(filename=saved_note_filename))
    assert restored_note is not None
    assert "szemes kávét" in read_note_body(restored_note)

    assert (att_dir / "coffee_photo.png").read_bytes() == b"PNG-COFFEE-BYTES"
    assert (get_documents_storage_dir() / "scan_001.pdf").read_bytes() == b"%PDF-1.4-FAKE"
