"""Integration tests for v10.5.0 Generalized Bank Import Engine (CSV/XLSX), reusable profiles, deduplication, pending payee/category review & merge, 1-click batch rollback, backup catalog, and HU i18n."""
from decimal import Decimal
import io
from urllib.parse import parse_qs, urlparse
import zipfile
import openpyxl
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.finance import (
    BankImportBatch,
    BankImportProfile,
    FinanceCategory,
    Payee,
    Transaction,
    Wallet,
)
from app.models.user import User


def _extract_stage_token(resp) -> str:
    loc = resp.headers.get("Location", "")
    qs = parse_qs(urlparse(loc).query)
    return qs.get("stage", [""])[0]


def test_v1050_csv_import_profile_dedup_pending_merge_and_rollback(client, app):
    """Test Hungarian CP1250 semicolon CSV import with saved profile, duplicate protection, pending payee merge in Inbox, and 1-click batch rollback."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v1050_adm", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.flush()

    wallet = Wallet(name="OTP HUF", owner_id=admin.id, currency_code="HUF", initial_balance=Decimal("200000"))
    cat_food = FinanceCategory(name="Élelmiszer", type="EXPENSE", color_code="#198754")
    existing_lidl = Payee(name="Lidl", category_type="MERCHANT", default_category=cat_food)
    db.session.add_all([wallet, cat_food, existing_lidl])
    db.session.commit()

    client.post("/login", data={"username": "v1050_adm", "password": "pass123"})

    # 1. Upload semicolon-delimited CP1250 CSV simulating an OTP export
    csv_text = (
        "Könyvelés dátuma;Összeg;Pénznem;Partner neve;Kategória;Közlemény;Tranzakció azonosító\n"
        "2026.11.05.;-12 450,00;HUF;LIDL 1042 BUDAPEST;;Kártyás vásárlás;OTP-001\n"
        "2026.11.18.;450 000,00;HUF;Munkahely Kft.;Bérjövedelem;Havi fizetés;OTP-002\n"
    )
    up_resp = client.post(
        "/admin/bank-imports/upload",
        data={"bank_file": (io.BytesIO(csv_text.encode("cp1250")), "otp_202611.csv")},
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    assert up_resp.status_code == 302
    token = _extract_stage_token(up_resp)
    assert token

    # 2. Preview & save reusable profile 'OTP Forint'
    pv_resp = client.post(
        "/admin/bank-imports/preview",
        data={
            "token": token,
            "wallet_id": str(wallet.id),
            "save_profile_name": "OTP Forint",
            "file_encoding": "auto",
            "csv_delimiter": "auto",
            "skip_rows": "0",
            "date_format": "auto",
            "amount_mode": "signed",
            "map_transaction_date": "Könyvelés dátuma",
            "map_amount": "Összeg",
            "map_currency": "Pénznem",
            "map_payee": "Partner neve",
            "map_category": "Kategória",
            "map_description": "Közlemény",
            "map_external_ref": "Tranzakció azonosító",
        },
        follow_redirects=True,
    )
    assert pv_resp.status_code == 200
    assert "otp_forint_idoszak_20261105-20261118" in pv_resp.data.decode("utf-8")

    profile = db.session.scalar(db.select(BankImportProfile).filter_by(name="OTP Forint"))
    assert profile is not None

    # 3. Execute import into pending transactions
    ex_resp = client.post(
        "/admin/bank-imports/execute",
        data={"token": token, "batch_name": "otp_fajl_idoszak_20261101-20261130"},
        follow_redirects=True,
    )
    assert ex_resp.status_code == 200

    batch = db.session.scalar(db.select(BankImportBatch).filter_by(batch_name="otp_fajl_idoszak_20261101-20261130"))
    assert batch is not None
    assert batch.rows_imported == 2
    assert batch.new_payees_count == 2
    assert batch.new_categories_count == 1

    txns = db.session.scalars(db.select(Transaction).filter_by(import_batch_id=batch.id)).all()
    assert len(txns) == 2
    assert all(t.is_pending_review is True for t in txns)

    # 4. Re-upload exact same file -> both rows must be detected as DUPLICATE (0 new)
    up2 = client.post(
        "/admin/bank-imports/upload",
        data={"bank_file": (io.BytesIO(csv_text.encode("cp1250")), "otp_202611_dup.csv")},
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    token2 = _extract_stage_token(up2)
    pv2 = client.post(
        "/admin/bank-imports/preview",
        data={
            "token": token2,
            "profile_id": str(profile.id),
            "wallet_id": str(wallet.id),
            "amount_mode": "signed",
            "map_transaction_date": "Könyvelés dátuma",
            "map_amount": "Összeg",
            "map_external_ref": "Tranzakció azonosító",
        },
        follow_redirects=True,
    )
    assert "DUPLICATE" in pv2.data.decode("utf-8")

    # 5. Inbox shows pending bank-imported payees & categories; merge 'LIDL 1042 BUDAPEST' into 'Lidl'
    inbox_html = client.get("/inbox").data.decode("utf-8")
    assert "LIDL 1042 BUDAPEST" in inbox_html
    assert "Bérjövedelem" in inbox_html

    pending_lidl = db.session.scalar(db.select(Payee).filter_by(name="LIDL 1042 BUDAPEST"))
    assert pending_lidl is not None and pending_lidl.is_pending_review is True
    merge_resp = client.post(
        f"/master-data/payees/{pending_lidl.id}/merge",
        data={"target_payee_id": str(existing_lidl.id), "next": "/inbox"},
        follow_redirects=True,
    )
    assert merge_resp.status_code == 200
    assert db.session.get(Payee, pending_lidl.id) is None
    reassigned = db.session.scalar(db.select(Transaction).filter_by(payee_id=existing_lidl.id))
    assert reassigned is not None and reassigned.total_amount == Decimal("12450.00")

    # Approve pending category 'Bérjövedelem'
    pending_cat = db.session.scalar(db.select(FinanceCategory).filter_by(name="Bérjövedelem"))
    assert pending_cat is not None and pending_cat.is_pending_review is True
    client.post(f"/master-data/finance-categories/{pending_cat.id}/approve", follow_redirects=True)
    db.session.expire_all()
    assert db.session.get(FinanceCategory, pending_cat.id).is_pending_review is False

    # 6. Backup export includes both new bank import tables
    bk = client.post(
        "/admin/backups/export",
        data={"tables": ["fin_wallets", "fin_bank_import_profiles", "fin_bank_import_batches", "fin_transactions"]},
    )
    assert bk.status_code == 200
    with zipfile.ZipFile(io.BytesIO(bk.data), "r") as zf:
        names = zf.namelist()
        assert any(n.endswith("_fin_bank_import_profiles.csv") for n in names)
        assert any(n.endswith("_fin_bank_import_batches.csv") for n in names)

    # 7. 1-click Batch Rollback deletes both imported transactions and the batch record
    rb = client.post(f"/admin/bank-imports/batches/{batch.id}/rollback", follow_redirects=True)
    assert rb.status_code == 200
    assert db.session.get(BankImportBatch, batch.id) is None
    assert len(db.session.scalars(db.select(Transaction).filter_by(import_batch_id=batch.id)).all()) == 0


def test_v1050_xlsx_import_skip_rows_debit_credit_and_hu_i18n(client, app):
    """Test XLSX import with 2 skipped bank title rows, separate Debit/Credit columns, and Hungarian UI localization."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v1050_xlsx", display_name="Csabi", is_admin=True, language="hu")
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.flush()

    wallet = Wallet(name="Revolut EUR", owner_id=admin.id, currency_code="EUR", initial_balance=Decimal("500"))
    db.session.add(wallet)
    db.session.commit()

    client.post("/login", data={"username": "v1050_xlsx", "password": "pass123"})

    # Build real XLSX in memory with 2 introductory summary rows to skip
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Statement"
    ws.append(["Revolut Account Statement", "", "", "", ""])
    ws.append(["Period: Nov 2026", "", "", "", ""])
    ws.append(["Date", "Merchant", "Debit", "Credit", "Note"])
    ws.append(["2026-11-10", "Bolt Food", 18.50, None, "Lunch"])
    ws.append(["2026-11-12", "Top-Up", None, 200.00, "Card topup"])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    up = client.post(
        "/admin/bank-imports/upload",
        data={"bank_file": (buf, "revolut_nov.xlsx")},
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    token = _extract_stage_token(up)
    assert token

    # First preview with skip_rows=2 to expose real headers and validate debit/credit parsing
    pv = client.post(
        "/admin/bank-imports/preview",
        data={
            "token": token,
            "wallet_id": str(wallet.id),
            "skip_rows": "2",
            "sheet_name": "Statement",
            "amount_mode": "debit_credit",
            "map_transaction_date": "Date",
            "map_debit_amount": "Debit",
            "map_credit_amount": "Credit",
            "map_payee": "Merchant",
            "map_description": "Note",
        },
        follow_redirects=True,
    )
    assert pv.status_code == 200
    hu_html = pv.data.decode("utf-8")
    assert "Banki kivonat importáló (CSV / XLSX)" in hu_html
    assert "Bolt Food" in hu_html

    ex = client.post(
        "/admin/bank-imports/execute",
        data={"token": token, "batch_name": "revolut_eur_20261101-20261130"},
        follow_redirects=True,
    )
    assert ex.status_code == 200

    txns = db.session.scalars(db.select(Transaction).order_by(Transaction.transaction_date.asc())).all()
    assert len(txns) == 2
    assert txns[0].transaction_type == "EXPENSE" and txns[0].total_amount == Decimal("18.50")
    assert txns[1].transaction_type == "INCOME" and txns[1].total_amount == Decimal("200.00")
