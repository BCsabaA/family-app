"""Integration tests for v10.6.0: Cross-source bank reconciliation (POSSIBLE_MATCH), split preservation, PayeeAlias auto-learning & resolution, safe rollback, backup catalog, and HU i18n."""
from datetime import date
from decimal import Decimal
import io
from urllib.parse import parse_qs, urlparse
import zipfile

from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.finance import (
    BankImportBatch,
    FinanceCategory,
    Payee,
    PayeeAlias,
    Transaction,
    Wallet,
)
from app.models.user import User
from app.services.finance_service import create_transaction


def _extract_stage_token(resp) -> str:
    loc = resp.headers.get("Location", "")
    qs = parse_qs(urlparse(loc).query)
    return qs.get("stage", [""])[0]


def test_v1060_reconcile_checkout_preserves_splits_learns_alias_and_safe_rollback(client, app):
    """Verify POSSIBLE_MATCH links bank row to shifted-date checkout txn preserving multi-splits, learns PayeeAlias, reuses alias next month, and rollback preserves reconciled checkout txn."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v1060_rec", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.flush()

    wallet = Wallet(name="OTP HUF", owner_id=admin.id, currency_code="HUF", initial_balance=Decimal("200000"))
    cat_food = FinanceCategory(name="Élelmiszer", type="EXPENSE", color_code="#198754")
    cat_home = FinanceCategory(name="Háztartás", type="EXPENSE", color_code="#0d6efd")
    payee_lidl = Payee(name="Lidl", category_type="MERCHANT", default_category=cat_food)
    db.session.add_all([wallet, cat_food, cat_home, payee_lidl])
    db.session.commit()

    # Existing multi-split shopping checkout on Friday 2026-11-06 (total 12,450 HUF)
    checkout_txn = create_transaction(
        transaction_type="EXPENSE",
        total_amount=Decimal("12450.00"),
        currency_code="HUF",
        transaction_date=date(2026, 11, 6),
        source_wallet_id=wallet.id,
        payee_id=payee_lidl.id,
        description="Shopping checkout: Weekly Groceries",
        splits=[
            {"category_id": cat_food.id, "amount": Decimal("9000.00"), "description": "Groceries"},
            {"category_id": cat_home.id, "amount": Decimal("3450.00"), "description": "Cleaning"},
        ],
    )

    client.post("/login", data={"username": "v1060_rec", "password": "pass123"})

    # 1. Bank statement settles on Monday 2026-11-09 (+3 days later) as 'LIDL 1042 BUDAPEST' + 1 brand new row
    csv_month1 = (
        "Dátum;Összeg;Partner;Közlemény;Ref\n"
        "2026.11.09.;-12 450,00;LIDL 1042 BUDAPEST;Kártyás vásárlás;OTP-M1-01\n"
        "2026.11.10.;-3 500,00;MOL KÚT 42;Üzemanyag;OTP-M1-02\n"
    )
    up1 = client.post(
        "/admin/bank-imports/upload",
        data={"bank_file": (io.BytesIO(csv_month1.encode("utf-8-sig")), "otp_nov.csv")},
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    tok1 = _extract_stage_token(up1)

    pv1 = client.post(
        "/admin/bank-imports/preview",
        data={
            "token": tok1,
            "wallet_id": str(wallet.id),
            "match_window_days": "4",
            "amount_mode": "signed",
            "map_transaction_date": "Dátum",
            "map_amount": "Összeg",
            "map_payee": "Partner",
            "map_description": "Közlemény",
            "map_external_ref": "Ref",
        },
        follow_redirects=True,
    )
    assert pv1.status_code == 200
    pv1_html = pv1.data.decode("utf-8")
    assert f"Existing Txn #{checkout_txn.id}" in pv1_html
    assert "MATCH" in pv1_html

    # 2. Execute: row 1 reconciled (default), row 2 imported as new pending
    ex1 = client.post(
        "/admin/bank-imports/execute",
        data={
            "token": tok1,
            "batch_name": "otp_nov_2026",
            "row_action_1": "reconcile",
            "row_action_2": "import_new",
            "learn_aliases": "1",
        },
        follow_redirects=True,
    )
    assert ex1.status_code == 200
    db.session.expire_all()

    batch1 = db.session.scalar(db.select(BankImportBatch).filter_by(batch_name="otp_nov_2026"))
    assert batch1 is not None
    assert batch1.rows_reconciled == 1
    assert batch1.rows_imported == 1

    # Verify checkout_txn preserved its 2 splits AND got reconciled metadata (no duplicate created)
    refreshed_checkout = db.session.get(Transaction, checkout_txn.id)
    assert refreshed_checkout is not None
    assert len(refreshed_checkout.splits) == 2
    assert refreshed_checkout.reconciled_batch_id == batch1.id
    assert refreshed_checkout.reconciled_at is not None
    assert refreshed_checkout.external_ref == f"ext:{wallet.id}:OTP-M1-01"
    assert db.session.scalar(db.select(db.func.count(Transaction.id))) == 2

    # Verify PayeeAlias was automatically learned for 'LIDL 1042 BUDAPEST' -> Lidl
    learned = db.session.scalar(db.select(PayeeAlias).filter_by(normalized_alias="lidl 1042 budapest"))
    assert learned is not None and learned.payee_id == payee_lidl.id

    # 3. Next month CSV contains 'LIDL 1042 BUDAPEST' again -> resolves to Lidl via alias (no new pending Payee!)
    csv_month2 = (
        "Dátum;Összeg;Partner;Közlemény;Ref\n"
        "2026.12.02.;-8 900,00;LIDL 1042 BUDAPEST;Kártyás vásárlás;OTP-M2-01\n"
    )
    up2 = client.post(
        "/admin/bank-imports/upload",
        data={"bank_file": (io.BytesIO(csv_month2.encode("utf-8-sig")), "otp_dec.csv")},
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    tok2 = _extract_stage_token(up2)
    pv2 = client.post(
        "/admin/bank-imports/preview",
        data={
            "token": tok2,
            "wallet_id": str(wallet.id),
            "amount_mode": "signed",
            "map_transaction_date": "Dátum",
            "map_amount": "Összeg",
            "map_payee": "Partner",
            "map_description": "Közlemény",
            "map_external_ref": "Ref",
        },
        follow_redirects=True,
    )
    assert "Alias" in pv2.data.decode("utf-8")

    client.post("/admin/bank-imports/execute", data={"token": tok2, "batch_name": "otp_dec_2026"}, follow_redirects=True)
    db.session.expire_all()
    dec_txn = db.session.scalar(db.select(Transaction).filter_by(external_ref=f"ext:{wallet.id}:OTP-M2-01"))
    assert dec_txn is not None
    assert dec_txn.payee_id == payee_lidl.id
    assert len(dec_txn.splits) == 1 and dec_txn.splits[0].category_id == cat_food.id

    # 4. Safe Rollback of batch1: deletes MOL imported txn, PRESERVES checkout_txn and clears its external_ref
    rb = client.post(f"/admin/bank-imports/batches/{batch1.id}/rollback", follow_redirects=True)
    assert rb.status_code == 200
    db.session.expire_all()

    assert db.session.get(BankImportBatch, batch1.id) is None
    still_there = db.session.get(Transaction, checkout_txn.id)
    assert still_there is not None
    assert len(still_there.splits) == 2
    assert still_there.external_ref is None
    assert still_there.reconciled_batch_id is None
    assert db.session.scalar(db.select(Transaction).filter_by(external_ref=f"ext:{wallet.id}:OTP-M1-02")) is None


def test_v1060_merge_payee_learns_alias_backup_and_hu_i18n(client, app):
    """Verify merging a pending payee creates a PayeeAlias, Backup exports fin_payee_aliases, and HU labels render."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v1060_hu", display_name="Csabi", is_admin=True, language="hu")
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.flush()

    spar = Payee(name="Spar", category_type="MERCHANT")
    raw_spar = Payee(name="INTERSPAR 024 BUDAPEST", category_type="MERCHANT", is_pending_review=True)
    db.session.add_all([spar, raw_spar])
    db.session.commit()

    client.post("/login", data={"username": "v1060_hu", "password": "pass123"})

    # Merge raw_spar into spar -> must create PayeeAlias
    m_resp = client.post(
        f"/master-data/payees/{raw_spar.id}/merge",
        data={"target_payee_id": str(spar.id)},
        follow_redirects=True,
    )
    assert m_resp.status_code == 200
    al = db.session.scalar(db.select(PayeeAlias).filter_by(normalized_alias="interspar 024 budapest"))
    assert al is not None and al.payee_id == spar.id

    # Verify HU UI on /admin/bank-imports renders learned alias card
    page_hu = client.get("/admin/bank-imports").data.decode("utf-8")
    assert "Tanult banki partner-aliasok" in page_hu
    assert "INTERSPAR 024 BUDAPEST" in page_hu

    # Verify Backup export includes fin_payee_aliases
    bk = client.post(
        "/admin/backups/export",
        data={"tables": ["fin_payees", "fin_payee_aliases"]},
    )
    assert bk.status_code == 200
    with zipfile.ZipFile(io.BytesIO(bk.data), "r") as zf:
        assert any(n.endswith("_fin_payee_aliases.csv") for n in zf.namelist())

def test_v1060_upload_header_row_16_with_blank_lines_reload_and_preset_profile(client, app):
    """Verify uploading an OTP-like XLSX with 15 metadata/blank lines and headers on physical row 16 immediately shows real column names, supports reload-headers, and works with preset profile on upload."""
    import openpyxl

    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v1060_otp", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.flush()

    wallet = Wallet(name="OTP HUF", owner_id=admin.id, currency_code="HUF", initial_balance=Decimal("100000"))
    db.session.add(wallet)
    db.session.commit()

    client.post("/login", data={"username": "v1060_otp", "password": "pass123"})

    def _make_otp_xlsx() -> io.BytesIO:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Tranzakciók"
        # Rows 1..15: metadata mixed with blank lines (physical row 16 is header)
        for i in range(1, 16):
            if i in (4, 9, 15):
                ws.append([None, None, None, None])
            else:
                ws.append([f"Fejadat sor {i}", "OTP Bank", None, None])
        ws.append(["Könyvelés dátuma", "Összeg", "Partner neve", "Közlemény"])
        ws.append(["2026.11.20.", -4990, "ROSSMANN 112", "Vásárlás"])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return buf

    # 1. Upload with header_row=16 -> real OTP column names appear immediately in Step 2 (no Column_1)
    up = client.post(
        "/admin/bank-imports/upload",
        data={"bank_file": (_make_otp_xlsx(), "otp_export.xlsx"), "header_row": "16"},
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    tok = _extract_stage_token(up)
    assert tok

    page = client.get(f"/admin/bank-imports?stage={tok}").data.decode("utf-8")
    assert "Könyvelés dátuma" in page
    assert "Partner neve" in page
    assert "ROSSMANN 112" in page
    assert 'value="16"' in page

    # 2. Save profile 'OTP 16' via preview using header_row=16
    pv = client.post(
        "/admin/bank-imports/preview",
        data={
            "token": tok,
            "wallet_id": str(wallet.id),
            "save_profile_name": "OTP 16",
            "header_row": "16",
            "amount_mode": "signed",
            "map_transaction_date": "Könyvelés dátuma",
            "map_amount": "Összeg",
            "map_payee": "Partner neve",
            "map_description": "Közlemény",
        },
        follow_redirects=True,
    )
    assert pv.status_code == 200
    assert "ROSSMANN 112" in pv.data.decode("utf-8")

    from app.models.finance import BankImportProfile
    prof = db.session.scalar(db.select(BankImportProfile).filter_by(name="OTP 16"))
    assert prof is not None and prof.skip_rows == 15

    # 3. Upload initially with default header_row=1, then use reload-headers to jump to row 16 without re-uploading
    up2 = client.post(
        "/admin/bank-imports/upload",
        data={"bank_file": (_make_otp_xlsx(), "otp_reload.xlsx"), "header_row": "1"},
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    tok2 = _extract_stage_token(up2)
    rl = client.post(
        "/admin/bank-imports/reload-headers",
        data={"token": tok2, "header_row": "16"},
        follow_redirects=True,
    )
    assert rl.status_code == 200
    assert "Könyvelés dátuma" in rl.data.decode("utf-8")

    # 4. Upload directly with preset profile_id (without even passing header_row) -> jumps straight to row 16
    up3 = client.post(
        "/admin/bank-imports/upload",
        data={"bank_file": (_make_otp_xlsx(), "otp_preset.xlsx"), "profile_id": str(prof.id)},
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    tok3 = _extract_stage_token(up3)
    p3 = client.get(f"/admin/bank-imports?stage={tok3}").data.decode("utf-8")
    assert "Könyvelés dátuma" in p3
    assert "ROSSMANN 112" in p3

def test_v1060_inline_preview_payee_and_category_override_learns_alias(client, app):
    """Verify inline Payee & Category overrides in Step 3 preview assign existing payees, learn PayeeAlias, support custom category overrides, and allow clearing unwanted payees."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v1060_inl", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.flush()

    wallet = Wallet(name="OTP HUF", owner_id=admin.id, currency_code="HUF", initial_balance=Decimal("100000"))
    cat_food = FinanceCategory(name="Élelmiszer", type="EXPENSE", color_code="#198754")
    cat_gift = FinanceCategory(name="Ajándék", type="EXPENSE", color_code="#d63384")
    payee_lidl = Payee(name="Lidl", category_type="MERCHANT", default_category=cat_food)
    db.session.add_all([wallet, cat_food, cat_gift, payee_lidl])
    db.session.commit()

    client.post("/login", data={"username": "v1060_inl", "password": "pass123"})

    csv_data = (
        "Dátum;Összeg;Partner;Közlemény;Ref\n"
        "2026.11.21.;-6 400,00;POS LIDL 9912 BP;Vásárlás;OTP-INL-1\n"
        "2026.11.22.;-4 200,00;POS WOLT *29381;Vacsora;OTP-INL-2\n"
        "2026.11.23.;-1 000,00;BANKI DÍJ KÖLTSÉG;Számlavezetés;OTP-INL-3\n"
    )
    up = client.post(
        "/admin/bank-imports/upload",
        data={"bank_file": (io.BytesIO(csv_data.encode("utf-8-sig")), "otp_inline.csv"), "header_row": "1"},
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    tok = _extract_stage_token(up)

    pv = client.post(
        "/admin/bank-imports/preview",
        data={
            "token": tok,
            "wallet_id": str(wallet.id),
            "header_row": "1",
            "amount_mode": "signed",
            "map_transaction_date": "Dátum",
            "map_amount": "Összeg",
            "map_payee": "Partner",
            "map_description": "Közlemény",
            "map_external_ref": "Ref",
        },
        follow_redirects=True,
    )
    assert pv.status_code == 200
    pv_html = pv.data.decode("utf-8")
    assert "bi_payee_1_container" in pv_html
    assert "bi_cat_1_container" in pv_html

    # Execute with inline overrides:
    # - Row 1: Reassign noisy 'POS LIDL 9912 BP' -> existing Lidl, but override category to Ajándék instead of Élelmiszer
    # - Row 2: Cleanly rename 'POS WOLT *29381' -> 'Wolt' via text input and assign Élelmiszer
    # - Row 3: Clear payee completely (no junk pending payee created)
    ex = client.post(
        "/admin/bank-imports/execute",
        data={
            "token": tok,
            "batch_name": "otp_inline_test",
            "learn_aliases": "1",
            "row_action_1": "import_new",
            "row_payee_id_1": str(payee_lidl.id),
            "row_payee_text_1": "Lidl",
            "row_category_id_1": str(cat_gift.id),
            "row_category_text_1": "Ajándék",
            "row_action_2": "import_new",
            "row_payee_id_2": "",
            "row_payee_text_2": "Wolt",
            "row_category_id_2": str(cat_food.id),
            "row_category_text_2": "Élelmiszer",
            "row_action_3": "import_new",
            "row_payee_id_3": "",
            "row_payee_text_3": "",
            "row_category_id_3": "",
            "row_category_text_3": "",
        },
        follow_redirects=True,
    )
    assert ex.status_code == 200
    db.session.expire_all()

    # Row 1: linked to Lidl with overridden category Ajándék, and alias learned
    t1 = db.session.scalar(db.select(Transaction).filter_by(external_ref=f"ext:{wallet.id}:OTP-INL-1"))
    assert t1 is not None and t1.payee_id == payee_lidl.id
    assert len(t1.splits) == 1 and t1.splits[0].category_id == cat_gift.id
    al_lidl = db.session.scalar(db.select(PayeeAlias).filter_by(normalized_alias="pos lidl 9912 bp"))
    assert al_lidl is not None and al_lidl.payee_id == payee_lidl.id

    # Row 2: created cleanly named 'Wolt' payee + learned alias for 'POS WOLT *29381'
    wolt = db.session.scalar(db.select(Payee).filter_by(name="Wolt"))
    assert wolt is not None
    al_wolt = db.session.scalar(db.select(PayeeAlias).filter_by(normalized_alias="pos wolt *29381"))
    assert al_wolt is not None and al_wolt.payee_id == wolt.id

    # Row 3: cleared payee -> payee_id is None and NO 'BANKI DÍJ KÖLTSÉG' payee was created
    t3 = db.session.scalar(db.select(Transaction).filter_by(external_ref=f"ext:{wallet.id}:OTP-INL-3"))
    assert t3 is not None and t3.payee_id is None
    assert db.session.scalar(db.select(Payee).filter_by(name="BANKI DÍJ KÖLTSÉG")) is None
