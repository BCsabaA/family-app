"""Generalized Bank Statement Import Engine (CSV / XLSX) with reusable profiles, dry-run preview, deduplication, pending master data creation, and 1-click batch rollback (v10.5.0)."""
from __future__ import annotations

import csv
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import io
import json
from pathlib import Path
import re
import time
import unicodedata
import uuid

from flask import current_app
from flask_login import current_user
from sqlalchemy import func

from app.extensions import db
from app.models.finance import (
    BankImportBatch,
    BankImportProfile,
    FinanceCategory,
    Payee,
    Transaction,
    TransactionSplit,
    Wallet,
)
from app.models.shopping import Currency


class BankImportError(Exception):
    """Raised when bank statement parsing, validation, or import fails."""


STAGING_TTL_SECONDS = 2 * 60 * 60
ALLOWED_EXTENSIONS = {".csv", ".xlsx"}
TOKEN_RE = re.compile(r"^[a-f0-9]{32}$")

LOGICAL_FIELDS: tuple[str, ...] = (
    "transaction_date",
    "amount",
    "debit_amount",
    "credit_amount",
    "currency",
    "payee",
    "category",
    "description",
    "description_extra",
    "external_ref",
)


def _get_current_user_id() -> int | None:
    if current_user and current_user.is_authenticated:
        return current_user.id
    return None


def _get_staging_dir() -> Path:
    d = Path(current_app.instance_path) / "bank_import_staging"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cleanup_stale_staged_imports() -> None:
    """Remove staged bank files older than STAGING_TTL_SECONDS."""
    staging_dir = _get_staging_dir()
    cutoff = time.time() - STAGING_TTL_SECONDS
    for p in staging_dir.iterdir():
        try:
            if p.is_file() and p.stat().st_mtime < cutoff:
                p.unlink(missing_ok=True)
        except OSError:
            pass


def _slugify(text: str, max_len: int = 40) -> str:
    norm = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", norm).strip("_").lower()
    return (slug or "bank_import")[:max_len]


def _validate_token(token: str) -> str:
    clean = (token or "").strip().lower()
    if not TOKEN_RE.match(clean):
        raise BankImportError("Invalid or expired import staging token.")
    return clean


def _load_staged_meta(token: str) -> dict:
    tok = _validate_token(token)
    meta_path = _get_staging_dir() / f"{tok}.json"
    if not meta_path.is_file():
        raise BankImportError("Staged bank file not found or expired. Please upload the file again.")
    return json.loads(meta_path.read_text(encoding="utf-8"))


def _save_staged_meta(token: str, meta: dict) -> None:
    tok = _validate_token(token)
    meta_path = _get_staging_dir() / f"{tok}.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def discard_staged_import(token: str) -> None:
    """Delete staged bank file and metadata JSON."""
    if not token or not TOKEN_RE.match(token.strip().lower()):
        return
    tok = token.strip().lower()
    staging_dir = _get_staging_dir()
    meta_path = staging_dir / f"{tok}.json"
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            data_file = staging_dir / meta.get("stored_filename", "")
            if data_file.is_file():
                data_file.unlink(missing_ok=True)
        except Exception:
            pass
        meta_path.unlink(missing_ok=True)


# =====================================================================
# FILE PARSING (CSV & XLSX)
# =====================================================================


def _decode_csv_bytes(raw_bytes: bytes, encoding_pref: str = "auto") -> tuple[str, str]:
    if encoding_pref and encoding_pref != "auto":
        try:
            return raw_bytes.decode(encoding_pref), encoding_pref
        except UnicodeDecodeError as exc:
            raise BankImportError(f"Could not decode CSV with encoding '{encoding_pref}'.") from exc

    for enc in ("utf-8-sig", "cp1250", "latin-1"):
        try:
            return raw_bytes.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace"), "utf-8"


def _detect_csv_delimiter(sample_text: str) -> str:
    first_lines = "\n".join(sample_text.splitlines()[:10])
    counts = {sep: first_lines.count(sep) for sep in (";", ",", "\t")}
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else ","


def _read_tabular_file(
    file_path: Path,
    file_ext: str,
    *,
    file_encoding: str = "auto",
    csv_delimiter: str = "auto",
    skip_rows: int = 0,
    sheet_name: str | None = None,
) -> dict:
    """Read a CSV or XLSX file starting after `skip_rows` into headers + list of raw row lists."""
    skip = max(0, int(skip_rows or 0))
    if file_ext == ".csv":
        raw_bytes = file_path.read_bytes()
        text_content, used_enc = _decode_csv_bytes(raw_bytes, file_encoding)
        used_delim = (
            csv_delimiter
            if csv_delimiter in (";", ",", "\t")
            else _detect_csv_delimiter(text_content)
        )
        reader = csv.reader(io.StringIO(text_content), delimiter=used_delim)
        all_rows = [row for row in reader if any(str(c).strip() != "" for c in row)]
        if skip >= len(all_rows):
            raise BankImportError("Skip rows exceeds the number of non-empty rows in the CSV file.")
        header_row = all_rows[skip]
        data_rows = all_rows[skip + 1 :]
        headers = _dedupe_headers(header_row)
        return {
            "headers": headers,
            "rows": data_rows,
            "detected_encoding": used_enc,
            "detected_delimiter": used_delim,
            "sheet_names": [],
            "active_sheet": None,
        }

    if file_ext == ".xlsx":
        try:
            import openpyxl
        except ImportError as exc:
            raise BankImportError("openpyxl is not installed. Run 'pip install openpyxl'.") from exc

        wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        try:
            sheet_names = list(wb.sheetnames)
            if not sheet_names:
                raise BankImportError("Excel workbook contains no sheets.")
            active_name = sheet_name if (sheet_name and sheet_name in sheet_names) else sheet_names[0]
            ws = wb[active_name]
            all_rows = []
            for row in ws.iter_rows(values_only=True):
                row_list = list(row)
                if any(c is not None and str(c).strip() != "" for c in row_list):
                    all_rows.append(row_list)
        finally:
            wb.close()

        if skip >= len(all_rows):
            raise BankImportError("Skip rows exceeds the number of non-empty rows in the Excel sheet.")
        header_row = all_rows[skip]
        data_rows = all_rows[skip + 1 :]
        headers = _dedupe_headers(header_row)
        return {
            "headers": headers,
            "rows": data_rows,
            "detected_encoding": "xlsx",
            "detected_delimiter": "xlsx",
            "sheet_names": sheet_names,
            "active_sheet": active_name,
        }

    raise BankImportError(f"Unsupported file format '{file_ext}'. Only .csv and .xlsx are supported.")


def _dedupe_headers(raw_header_row: list) -> list[str]:
    seen: dict[str, int] = {}
    headers: list[str] = []
    for idx, cell in enumerate(raw_header_row):
        base = str(cell).strip() if cell is not None and str(cell).strip() != "" else f"Column_{idx + 1}"
        count = seen.get(base, 0)
        seen[base] = count + 1
        headers.append(base if count == 0 else f"{base} ({count + 1})")
    return headers


def stage_uploaded_bank_file(file_storage) -> dict:
    """Save uploaded CSV/XLSX to staging and return token + initial file inspection."""
    cleanup_stale_staged_imports()
    if file_storage is None or not getattr(file_storage, "filename", ""):
        raise BankImportError("Please select a .csv or .xlsx bank statement file.")

    orig_name = Path(file_storage.filename).name
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise BankImportError("Unsupported file type. Please upload a .csv or .xlsx file.")

    token = uuid.uuid4().hex
    stored_filename = f"{token}{ext}"
    file_path = _get_staging_dir() / stored_filename
    file_storage.save(file_path)

    try:
        parsed = _read_tabular_file(file_path, ext)
    except Exception as exc:
        file_path.unlink(missing_ok=True)
        if isinstance(exc, BankImportError):
            raise
        raise BankImportError(f"Could not read uploaded bank file: {exc}") from exc

    meta = {
        "token": token,
        "original_filename": orig_name,
        "stored_filename": stored_filename,
        "file_ext": ext,
        "detected_encoding": parsed["detected_encoding"],
        "detected_delimiter": parsed["detected_delimiter"],
        "sheet_names": parsed["sheet_names"],
        "active_sheet": parsed["active_sheet"],
        "headers": parsed["headers"],
        "sample_rows": [
            [("" if c is None else str(c)) for c in row[: len(parsed["headers"])]]
            for row in parsed["rows"][:5]
        ],
        "total_data_rows": len(parsed["rows"]),
        "config": {
            "profile_id": None,
            "wallet_id": None,
            "batch_name": "",
            "file_encoding": "auto",
            "csv_delimiter": "auto",
            "skip_rows": 0,
            "sheet_name": parsed["active_sheet"] or "",
            "date_format": "auto",
            "amount_mode": "signed",
            "invert_sign": False,
            "mapping": {},
        },
        "preview": None,
    }
    _save_staged_meta(token, meta)
    return meta


def get_staged_bank_import(token: str) -> dict | None:
    if not token or not TOKEN_RE.match(token.strip().lower()):
        return None
    try:
        return _load_staged_meta(token)
    except BankImportError:
        return None


# =====================================================================
# VALUE PARSERS (DATES & AMOUNTS)
# =====================================================================


def _parse_bank_date(raw_val, date_format: str = "auto") -> date:
    if isinstance(raw_val, datetime):
        return raw_val.date()
    if isinstance(raw_val, date):
        return raw_val

    s = str(raw_val or "").strip()
    if not s:
        raise ValueError("Missing date")

    if date_format and date_format != "auto":
        return datetime.strptime(s, date_format).date()

    # Strip trailing time portion if ISO-like ('2026-11-15 14:22:01' or '2026-11-15T14:22:01')
    date_part = s.split("T")[0].split(" ")[0].strip()
    patterns = (
        "%Y-%m-%d",
        "%Y.%m.%d",
        "%Y.%m.%d.",
        "%Y/%m/%d",
        "%d.%m.%Y",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%m/%d/%Y",
        "%Y%m%d",
    )
    for fmt in patterns:
        try:
            return datetime.strptime(date_part, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unrecognized date format: '{s}'")


def _parse_bank_amount(raw_val) -> Decimal:
    if raw_val is None or str(raw_val).strip() == "":
        return Decimal("0.00")
    if isinstance(raw_val, (int, float, Decimal)):
        return Decimal(str(raw_val)).quantize(Decimal("0.01"))

    s = str(raw_val).strip()
    # Remove spaces, NBSP, thin spaces, and common currency tokens
    s = s.replace("\xa0", "").replace("\u202f", "").replace(" ", "")
    s = re.sub(r"(?i)(HUF|EUR|USD|RON|GBP|CHF|Ft|€|\$|£)", "", s).strip()
    # Handle accounting parentheses '(123.45)' -> '-123.45'
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]

    if not s:
        return Decimal("0.00")

    # Determine decimal separator cleanly for both EU ('1.234,56') and US ('1,234.56')
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        # Single comma with 1-2 digits after it is decimal; 3 digits after comma could be thousands
        parts = s.split(",")
        if len(parts) == 2 and len(parts[1]) in (1, 2):
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")

    try:
        return Decimal(s).quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise ValueError(f"Invalid amount: '{raw_val}'") from exc


def _build_row_fingerprint(
    wallet_id: int,
    txn_date: date,
    txn_type: str,
    amount: Decimal,
    currency: str,
    payee_name: str,
    description: str,
    occurrence_idx: int,
) -> str:
    payload = "|".join(
        [
            str(wallet_id),
            txn_date.isoformat(),
            txn_type,
            f"{amount:.2f}",
            currency.upper(),
            payee_name.strip().lower(),
            description.strip().lower(),
            str(occurrence_idx),
        ]
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]
    return f"imp:{digest}"


# =====================================================================
# PROFILE CRUD & DRY-RUN PREVIEW
# =====================================================================


def save_bank_import_profile(
    *,
    name: str,
    default_wallet_id: int | None,
    file_encoding: str,
    csv_delimiter: str,
    skip_rows: int,
    sheet_name: str | None,
    date_format: str,
    amount_mode: str,
    invert_sign: bool,
    mapping: dict[str, str],
    profile_id: int | None = None,
) -> BankImportProfile:
    clean_name = (name or "").strip()[:120]
    if not clean_name:
        raise BankImportError("Profile name is required to save a bank import mapping.")

    profile = db.session.get(BankImportProfile, profile_id) if profile_id else None
    if profile is None:
        profile = db.session.scalar(
            db.select(BankImportProfile).filter(func.lower(BankImportProfile.name) == clean_name.lower())
        )

    clean_map = {k: (mapping.get(k) or "").strip() for k in LOGICAL_FIELDS if (mapping.get(k) or "").strip()}
    if profile:
        profile.name = clean_name
        profile.default_wallet_id = default_wallet_id
        profile.file_encoding = (file_encoding or "auto")[:32]
        profile.csv_delimiter = (csv_delimiter or "auto")[:8]
        profile.skip_rows = max(0, int(skip_rows or 0))
        profile.sheet_name = (sheet_name or "").strip()[:120] or None
        profile.date_format = (date_format or "auto").strip()[:32] or "auto"
        profile.amount_mode = "debit_credit" if amount_mode == "debit_credit" else "signed"
        profile.invert_sign = bool(invert_sign)
        profile.column_mapping_json = json.dumps(clean_map, ensure_ascii=False)
    else:
        profile = BankImportProfile(
            name=clean_name,
            default_wallet_id=default_wallet_id,
            file_encoding=(file_encoding or "auto")[:32],
            csv_delimiter=(csv_delimiter or "auto")[:8],
            skip_rows=max(0, int(skip_rows or 0)),
            sheet_name=(sheet_name or "").strip()[:120] or None,
            date_format=(date_format or "auto").strip()[:32] or "auto",
            amount_mode="debit_credit" if amount_mode == "debit_credit" else "signed",
            invert_sign=bool(invert_sign),
            column_mapping_json=json.dumps(clean_map, ensure_ascii=False),
            created_by_id=_get_current_user_id(),
        )
        db.session.add(profile)

    db.session.commit()
    return profile


def delete_bank_import_profile(profile_id: int) -> None:
    profile = db.session.get(BankImportProfile, profile_id)
    if not profile:
        raise BankImportError("Bank import profile not found.")
    db.session.delete(profile)
    db.session.commit()


def _parse_rows_with_config(meta: dict, config: dict) -> dict:
    """Parse all rows from a staged file using `config` and classify as NEW / DUPLICATE / ERROR."""
    wallet_id = config.get("wallet_id")
    wallet = db.session.get(Wallet, int(wallet_id)) if wallet_id else None
    if not wallet:
        raise BankImportError("Please select a target wallet for the imported transactions.")

    file_path = _get_staging_dir() / meta["stored_filename"]
    if not file_path.is_file():
        raise BankImportError("Staged file no longer exists. Please upload again.")

    parsed = _read_tabular_file(
        file_path,
        meta["file_ext"],
        file_encoding=config.get("file_encoding", "auto"),
        csv_delimiter=config.get("csv_delimiter", "auto"),
        skip_rows=int(config.get("skip_rows", 0) or 0),
        sheet_name=config.get("sheet_name") or None,
    )
    headers = parsed["headers"]
    header_idx = {h: i for i, h in enumerate(headers)}
    mapping = config.get("mapping") or {}
    amount_mode = "debit_credit" if config.get("amount_mode") == "debit_credit" else "signed"
    invert_sign = bool(config.get("invert_sign"))
    date_format = config.get("date_format", "auto") or "auto"

    date_col = mapping.get("transaction_date", "")
    if not date_col or date_col not in header_idx:
        raise BankImportError("Please map the Transaction Date column.")

    if amount_mode == "signed":
        amt_col = mapping.get("amount", "")
        if not amt_col or amt_col not in header_idx:
            raise BankImportError("Please map the Amount column for signed-amount mode.")
    else:
        deb_col = mapping.get("debit_amount", "")
        cred_col = mapping.get("credit_amount", "")
        if (not deb_col or deb_col not in header_idx) and (not cred_col or cred_col not in header_idx):
            raise BankImportError("Please map at least one Debit or Credit column.")

    # Preload existing refs, payees, categories, currencies for fast lookup
    existing_refs = set(
        db.session.scalars(
            db.select(Transaction.external_ref).filter(Transaction.external_ref.is_not(None))
        ).all()
    )
    existing_payees = {
        p.name.strip().lower(): p
        for p in db.session.scalars(db.select(Payee)).all()
    }
    existing_cats = {
        c.name.strip().lower(): c
        for c in db.session.scalars(db.select(FinanceCategory)).all()
    }
    valid_currencies = set(db.session.scalars(db.select(Currency.code)).all())

    def _cell(row: list, logical_key: str):
        col_name = mapping.get(logical_key, "")
        if not col_name or col_name not in header_idx:
            return None
        idx = header_idx[col_name]
        return row[idx] if idx < len(row) else None

    occurrence_counter: dict[tuple, int] = {}
    seen_refs_in_file: set[str] = set()
    parsed_items: list[dict] = []
    new_payees: set[str] = set()
    new_categories: set[str] = set()
    period_from: date | None = None
    period_to: date | None = None

    counts = {"total": 0, "new": 0, "duplicate": 0, "error": 0}

    for row_num, row in enumerate(parsed["rows"], start=1):
        counts["total"] += 1
        try:
            txn_date = _parse_bank_date(_cell(row, "transaction_date"), date_format)

            if amount_mode == "signed":
                raw_amt = _parse_bank_amount(_cell(row, "amount"))
                if invert_sign:
                    raw_amt = -raw_amt
                if raw_amt == 0:
                    raise ValueError("Zero-amount row skipped")
                txn_type = "INCOME" if raw_amt > 0 else "EXPENSE"
                abs_amt = abs(raw_amt)
            else:
                deb = abs(_parse_bank_amount(_cell(row, "debit_amount")))
                cred = abs(_parse_bank_amount(_cell(row, "credit_amount")))
                if deb > 0 and cred == 0:
                    txn_type = "EXPENSE"
                    abs_amt = deb
                elif cred > 0 and deb == 0:
                    txn_type = "INCOME"
                    abs_amt = cred
                elif deb == 0 and cred == 0:
                    raise ValueError("Zero-amount row skipped")
                else:
                    net = cred - deb
                    if net == 0:
                        raise ValueError("Net zero row skipped")
                    txn_type = "INCOME" if net > 0 else "EXPENSE"
                    abs_amt = abs(net)

            raw_curr = str(_cell(row, "currency") or "").strip().upper()
            curr_code = raw_curr if raw_curr in valid_currencies else wallet.currency_code

            payee_name = str(_cell(row, "payee") or "").strip()[:120]
            cat_name = str(_cell(row, "category") or "").strip()[:100]
            desc_1 = str(_cell(row, "description") or "").strip()
            desc_2 = str(_cell(row, "description_extra") or "").strip()
            description = " — ".join([x for x in (desc_1, desc_2) if x])[:255]

            raw_ext_ref = str(_cell(row, "external_ref") or "").strip()[:120]
            if raw_ext_ref:
                ext_ref = f"ext:{wallet.id}:{raw_ext_ref}"[:128]
            else:
                occ_key = (txn_date.isoformat(), txn_type, f"{abs_amt:.2f}", curr_code, payee_name.lower(), description.lower())
                occ_idx = occurrence_counter.get(occ_key, 0) + 1
                occurrence_counter[occ_key] = occ_idx
                ext_ref = _build_row_fingerprint(
                    wallet.id, txn_date, txn_type, abs_amt, curr_code, payee_name, description, occ_idx
                )

            is_dup = (ext_ref in existing_refs) or (ext_ref in seen_refs_in_file)
            seen_refs_in_file.add(ext_ref)

            if period_from is None or txn_date < period_from:
                period_from = txn_date
            if period_to is None or txn_date > period_to:
                period_to = txn_date

            payee_is_new = bool(payee_name) and (payee_name.lower() not in existing_payees)
            cat_is_new = bool(cat_name) and (cat_name.lower() not in existing_cats)

            if is_dup:
                counts["duplicate"] += 1
                row_status = "DUPLICATE"
            else:
                counts["new"] += 1
                row_status = "NEW"
                if payee_is_new:
                    new_payees.add(payee_name)
                if cat_is_new:
                    new_categories.add(cat_name)

            parsed_items.append(
                {
                    "row_num": row_num,
                    "status": row_status,
                    "error": "",
                    "transaction_date": txn_date.isoformat(),
                    "transaction_type": txn_type,
                    "amount": f"{abs_amt:.2f}",
                    "currency_code": curr_code,
                    "payee_name": payee_name,
                    "payee_is_new": payee_is_new,
                    "category_name": cat_name,
                    "category_is_new": cat_is_new,
                    "description": description,
                    "external_ref": ext_ref,
                }
            )
        except Exception as exc:
            counts["error"] += 1
            parsed_items.append(
                {
                    "row_num": row_num,
                    "status": "ERROR",
                    "error": str(exc),
                    "transaction_date": "",
                    "transaction_type": "",
                    "amount": "",
                    "currency_code": wallet.currency_code,
                    "payee_name": "",
                    "payee_is_new": False,
                    "category_name": "",
                    "category_is_new": False,
                    "description": "",
                    "external_ref": "",
                }
            )

    # Suggest clean batch name like 'otp_fajl_idoszak_20261101-20261130'
    profile_obj = db.session.get(BankImportProfile, int(config["profile_id"])) if config.get("profile_id") else None
    base_label = _slugify(profile_obj.name if profile_obj else Path(meta["original_filename"]).stem, max_len=36)
    if period_from and period_to:
        suggested_batch = f"{base_label}_idoszak_{period_from.strftime('%Y%m%d')}-{period_to.strftime('%Y%m%d')}"
    else:
        suggested_batch = f"{base_label}_{date.today().strftime('%Y%m%d')}"

    return {
        "headers": headers,
        "sheet_names": parsed["sheet_names"],
        "active_sheet": parsed["active_sheet"],
        "sample_rows": [
            [("" if c is None else str(c)) for c in row[: len(headers)]]
            for row in parsed["rows"][:5]
        ],
        "counts": counts,
        "period_from": period_from.isoformat() if period_from else None,
        "period_to": period_to.isoformat() if period_to else None,
        "suggested_batch_name": suggested_batch,
        "new_payees": sorted(new_payees),
        "new_categories": sorted(new_categories),
        "parsed_items": parsed_items,
    }


def preview_staged_bank_import(token: str, config: dict) -> dict:
    """Apply column mapping & options to a staged file, persist preview summary, and return metadata."""
    meta = _load_staged_meta(token)
    result = _parse_rows_with_config(meta, config)

    meta["headers"] = result["headers"]
    meta["sheet_names"] = result["sheet_names"]
    meta["active_sheet"] = result["active_sheet"]
    meta["sample_rows"] = result["sample_rows"]
    meta["total_data_rows"] = result["counts"]["total"]
    meta["config"] = config
    if not (config.get("batch_name") or "").strip():
        meta["config"]["batch_name"] = result["suggested_batch_name"]

    meta["preview"] = {
        "counts": result["counts"],
        "period_from": result["period_from"],
        "period_to": result["period_to"],
        "suggested_batch_name": result["suggested_batch_name"],
        "new_payees": result["new_payees"],
        "new_categories": result["new_categories"],
        "sample_parsed": result["parsed_items"][:30],
    }
    _save_staged_meta(token, meta)
    return meta


def execute_staged_bank_import(token: str, batch_name_override: str | None = None) -> BankImportBatch:
    """Commit all NEW rows from the staged bank import into pending Transactions, creating pending Payees/Categories as needed."""
    meta = _load_staged_meta(token)
    config = meta.get("config") or {}
    result = _parse_rows_with_config(meta, config)

    wallet = db.session.get(Wallet, int(config["wallet_id"]))
    if not wallet:
        raise BankImportError("Selected target wallet not found.")

    final_batch_name = (
        (batch_name_override or "").strip()
        or (config.get("batch_name") or "").strip()
        or result["suggested_batch_name"]
    )[:160]

    user_id = _get_current_user_id()
    batch = BankImportBatch(
        batch_name=final_batch_name,
        profile_id=int(config["profile_id"]) if config.get("profile_id") else None,
        wallet_id=wallet.id,
        original_filename=meta["original_filename"][:255],
        period_from=date.fromisoformat(result["period_from"]) if result["period_from"] else None,
        period_to=date.fromisoformat(result["period_to"]) if result["period_to"] else None,
        rows_total=result["counts"]["total"],
        rows_imported=0,
        rows_skipped_duplicate=result["counts"]["duplicate"],
        rows_skipped_error=result["counts"]["error"],
        new_payees_count=0,
        new_categories_count=0,
        imported_by_id=user_id,
    )
    db.session.add(batch)
    db.session.flush()

    payee_cache = {
        p.name.strip().lower(): p
        for p in db.session.scalars(db.select(Payee)).all()
    }
    cat_cache = {
        c.name.strip().lower(): c
        for c in db.session.scalars(db.select(FinanceCategory)).all()
    }

    imported_count = 0
    created_payees = 0
    created_cats = 0

    for item in result["parsed_items"]:
        if item["status"] != "NEW":
            continue

        txn_type = item["transaction_type"]
        abs_amt = Decimal(item["amount"])
        txn_date = date.fromisoformat(item["transaction_date"])
        curr_code = item["currency_code"]

        payee_obj = None
        if item["payee_name"]:
            key = item["payee_name"].strip().lower()
            payee_obj = payee_cache.get(key)
            if payee_obj is None:
                payee_obj = Payee(
                    name=item["payee_name"][:120],
                    category_type="EMPLOYER" if txn_type == "INCOME" else "MERCHANT",
                    is_active=True,
                    is_pending_review=True,
                    created_by_id=user_id,
                )
                db.session.add(payee_obj)
                db.session.flush()
                payee_cache[key] = payee_obj
                created_payees += 1

        cat_obj = None
        if item["category_name"]:
            ckey = item["category_name"].strip().lower()
            cat_obj = cat_cache.get(ckey)
            if cat_obj is None:
                cat_obj = FinanceCategory(
                    name=item["category_name"][:100],
                    type="INCOME" if txn_type == "INCOME" else "EXPENSE",
                    color_code="#fd7e14",
                    is_active=True,
                    is_pending_review=True,
                    created_by_id=user_id,
                )
                db.session.add(cat_obj)
                db.session.flush()
                cat_cache[ckey] = cat_obj
                created_cats += 1
        elif payee_obj and payee_obj.default_category_id:
            cat_obj = payee_obj.default_category

        txn = Transaction(
            transaction_type=txn_type,
            transaction_date=txn_date,
            source_wallet_id=wallet.id if txn_type == "EXPENSE" else None,
            target_wallet_id=wallet.id if txn_type == "INCOME" else None,
            payee_id=payee_obj.id if payee_obj else None,
            total_amount=abs_amt,
            currency_code=curr_code,
            description=(item["description"] or f"Bank import: {final_batch_name}")[:255],
            is_split=bool(cat_obj),
            is_pending_review=True,
            import_batch_id=batch.id,
            external_ref=item["external_ref"],
            user_id=user_id,
        )
        db.session.add(txn)
        db.session.flush()

        if cat_obj:
            db.session.add(
                TransactionSplit(
                    transaction_id=txn.id,
                    category_id=cat_obj.id,
                    amount=abs_amt,
                    description=(item["description"] or None),
                )
            )
        imported_count += 1

    batch.rows_imported = imported_count
    batch.new_payees_count = created_payees
    batch.new_categories_count = created_cats
    db.session.commit()

    discard_staged_import(token)
    return batch


def rollback_bank_import_batch(batch_id: int) -> dict:
    """Delete all transactions belonging to a bank import batch and remove the batch entry."""
    batch = db.session.get(BankImportBatch, batch_id)
    if not batch:
        raise BankImportError("Bank import batch not found.")

    batch_name = batch.batch_name
    txns = db.session.scalars(
        db.select(Transaction).filter_by(import_batch_id=batch.id)
    ).all()
    deleted_txns = len(txns)
    for txn in txns:
        db.session.delete(txn)

    db.session.delete(batch)
    db.session.commit()
    return {"batch_name": batch_name, "deleted_transactions": deleted_txns}
