"""Integration tests for v7.8.0 Centralized File Attachments (upload, list, view, download, rename, delete)."""
import io
from decimal import Decimal
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.attachment import Attachment
from app.models.finance import Wallet
from app.models.inventory import InventoryItem, InventoryUnit
from app.models.user import User
from app.services.finance_service import create_transaction


def test_v780_attachments_lifecycle_for_transactions_and_inventory_items(client, app, tmp_path):
    """Verify uploading, listing, renaming, viewing, downloading, and deleting attachments."""
    app.config["ATTACHMENTS_STORAGE_DIR"] = str(tmp_path / "v780_attachments")
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="att_admin", display_name="Attachment Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    wallet = Wallet(
        name="Family Account",
        owner_id=admin.id,
        currency_code="HUF",
        initial_balance=Decimal("50000.00"),
        is_active=True,
    )
    unit = InventoryUnit(code="pcs", name="Pieces", allow_decimals=False, is_active=True)
    db.session.add_all([wallet, unit])
    db.session.flush()

    txn = create_transaction(
        transaction_type="EXPENSE",
        total_amount=Decimal("12990.00"),
        currency_code="HUF",
        source_wallet_id=wallet.id,
        description="Hardware store receipt",
    )
    item = InventoryItem(
        name="Cordless Drill",
        sku="DRILL-18V",
        unit_id=unit.id,
        is_stocked=True,
        is_active=True,
    )
    db.session.add(item)
    db.session.commit()

    client.post("/login", data={"username": "att_admin", "password": "pass123"})

    # 1. Upload a PDF receipt attachment to the Finance Transaction
    pdf_bytes = b"%PDF-1.4 Fake Receipt PDF Content"
    up_resp = client.post(
        "/attachments/upload",
        data={
            "entity_type": "transaction",
            "entity_id": str(txn.id),
            "display_name": "OBI Receipt PDF",
            "file": (io.BytesIO(pdf_bytes), "obi_receipt_2026.pdf"),
            "next": "/finance/transactions",
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert up_resp.status_code == 200
    assert b"OBI Receipt PDF" in up_resp.data

    att = db.session.scalar(
        db.select(Attachment).filter_by(entity_type="transaction", entity_id=txn.id)
    )
    assert att is not None
    assert att.display_name == "OBI Receipt PDF"
    assert att.file_size == len(pdf_bytes)

    # 2. Upload a warranty image attachment to the Inventory Item
    img_bytes = b"\x89PNG\r\n\x1a\nFake PNG Warranty Image"
    up_item_resp = client.post(
        "/attachments/upload",
        data={
            "entity_type": "inventory_item",
            "entity_id": str(item.id),
            "display_name": "3-Year Warranty Card",
            "file": (io.BytesIO(img_bytes), "warranty_drill.png"),
            "next": "/master-data/items",
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert up_item_resp.status_code == 200
    assert b"3-Year Warranty Card" in up_item_resp.data

    # 3. Rename the transaction attachment
    ren_resp = client.post(
        f"/attachments/{att.id}/rename",
        data={"display_name": "OBI Invoice #9981", "next": "/finance/transactions"},
        follow_redirects=True,
    )
    assert ren_resp.status_code == 200
    db.session.refresh(att)
    assert att.display_name == "OBI Invoice #9981"

    # 4. View inline & Download attachment
    view_resp = client.get(f"/attachments/{att.id}/view")
    assert view_resp.status_code == 200
    assert view_resp.data == pdf_bytes
    view_resp.close()

    dl_resp = client.get(f"/attachments/{att.id}/download")
    assert dl_resp.status_code == 200
    assert dl_resp.data == pdf_bytes
    dl_resp.close()

    # 5. Delete attachment and verify removal from DB
    del_resp = client.post(
        f"/attachments/{att.id}/delete",
        data={"next": "/finance/transactions"},
        follow_redirects=True,
    )
    assert del_resp.status_code == 200
    assert db.session.get(Attachment, att.id) is None
