"""Generalized Bank Statement Import Engine (CSV / XLSX) with reusable profiles, dry-run preview, cross-source reconciliation (POSSIBLE_MATCH), Payee Aliases, deduplication, and safe 1-click batch rollback (v10.6.0)."""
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
    PayeeAlias,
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
DEFAULT_MATCH_WINDOW_DAYS = 4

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
# PAYEE ALIAS HELPERS (v10.6.0)
# =====================================================================


def normalize_payee_alias(raw_name: str) -> str:
    """Collapse internal whitespace and lowercase a bank payee string for deterministic matching."""
    return " ".join((raw_name or "").strip().lower().split())[:160]


def upsert_payee_alias(alias_name: str, payee_id: int, *, commit: bool = False) -> tuple[PayeeAlias | None, bool]:
    """Learn or update a bank payee alias mapping to `payee_id`. Returns (alias_obj, created_flag)."""
    clean_alias = " ".join((alias_name or "").strip().split())[:160]
    norm = normalize_payee_alias(clean_alias)
    if not norm:
        return None, False

    target = db.session.get(Payee, payee_id)
    if target is None:
        raise BankImportError("Target payee not found for alias.")

    # Do not store a redundant alias identical to the canonical payee name
    if normalize_payee_alias(target.name) == norm:
        return None, False

    existing = db.session.scalar(
        db.select(PayeeAlias).filter_by(normalized_alias=norm)
    )
    if existing:
        existing.alias_name = clean_alias
        existing.payee_id = target.id
        if commit:
            db.session.commit()
        return existing, False

    alias = PayeeAlias(
        alias_name=clean_alias,
        normalized_alias=norm,
        payee_id=target.id,
        created_by_id=_get_current_user_id(),
    )
    db.session.add(alias)
    if commit:
        db.session.commit()
    else:
        db.session.flush()
    return alias, True


def delete_payee_alias(alias_id: int) -> None:
    """Delete a saved PayeeAlias mapping."""
    alias = db.session.get(PayeeAlias, alias_id)
    if not alias:
        raise BankImportError("Payee alias not found.")
    db.session.delete(alias)
    db.session.commit()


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




def _dedupe_headers(raw_header_row: list) -> list[str]:
    seen: dict[str, int] = {}
    headers: list[str] = []
    for idx, cell in enumerate(raw_header_row):
        base = str(cell).strip() if cell is not None and str(cell).strip() != "" else f"Column_{idx + 1}"
        count = seen.get(base, 0)
        seen[base] = count + 1
        headers.append(base if count == 0 else f"{base} ({count + 1})")
    return headers


def _detect_csv_delimiter(sample_text: str, skip_rows: int = 0) -> str:
    lines = sample_text.splitlines()
    start = min(max(0, int(skip_rows or 0)), max(0, len(lines) - 1))
    window = "\n".join(lines[start : start + 10])
    counts = {sep: window.count(sep) for sep in (";", ",", "\t")}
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
    """Read a CSV or XLSX file using exact 1-based physical header row (skip_rows = header_row - 1)."""
    skip = max(0, int(skip_rows or 0))
    if file_ext == ".csv":
        raw_bytes = file_path.read_bytes()
        text_content, used_enc = _decode_csv_bytes(raw_bytes, file_encoding)
        used_delim = (
            csv_delimiter
            if csv_delimiter in (";", ",", "\t")
            else _detect_csv_delimiter(text_content, skip_rows=skip)
        )
        raw_rows = list(csv.reader(io.StringIO(text_content), delimiter=used_delim))
        if skip >= len(raw_rows):
            raise BankImportError("Header row number exceeds the total number of rows in the CSV file.")
        header_row = raw_rows[skip]
        data_rows = [row for row in raw_rows[skip + 1 :] if any(str(c).strip() != "" for c in row)]
        max_cols = max([len(header_row)] + [len(r) for r in data_rows[:5]], default=len(header_row))
        padded_header = list(header_row) + [None] * max(0, max_cols - len(header_row))
        headers = _dedupe_headers(padded_header)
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
            raw_rows = [list(row) for row in ws.iter_rows(values_only=True)]
        finally:
            wb.close()

        if skip >= len(raw_rows):
            raise BankImportError("Header row number exceeds the total number of rows in the Excel sheet.")
        header_row = raw_rows[skip]
        data_rows = [
            row
            for row in raw_rows[skip + 1 :]
            if any(c is not None and str(c).strip() != "" for c in row)
        ]

        # Trim trailing completely empty Excel columns while keeping full width of header & sample data
        widths = []
        for row in [header_row] + data_rows[:10]:
            last_non_empty = 0
            for idx, val in enumerate(row, start=1):
                if val is not None and str(val).strip() != "":
                    last_non_empty = idx
            widths.append(last_non_empty)
        effective_width = max(widths, default=len(header_row))
        padded_header = list(header_row[:effective_width]) + [None] * max(0, effective_width - len(header_row))
        headers = _dedupe_headers(padded_header)
        return {
            "headers": headers,
            "rows": data_rows,
            "detected_encoding": "xlsx",
            "detected_delimiter": "xlsx",
            "sheet_names": sheet_names,
            "active_sheet": active_name,
        }

    raise BankImportError(f"Unsupported file format '{file_ext}'. Only .csv and .xlsx are supported.")


def stage_uploaded_bank_file(
    file_storage,
    *,
    header_row: int | None = None,
    profile_id: int | None = None,
) -> dict:
    """Save uploaded CSV/XLSX to staging using the specified 1-based header_row (and optional saved profile)."""
    cleanup_stale_staged_imports()
    if file_storage is None or not getattr(file_storage, "filename", ""):
        raise BankImportError("Please select a .csv or .xlsx bank statement file.")

    orig_name = Path(file_storage.filename).name
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise BankImportError("Unsupported file type. Please upload a .csv or .xlsx file.")

    profile = db.session.get(BankImportProfile, int(profile_id)) if profile_id else None
    if header_row is not None:
        skip_rows = max(0, int(header_row) - 1)
    elif profile is not None:
        skip_rows = max(0, int(profile.skip_rows or 0))
    else:
        skip_rows = 0

    file_encoding = profile.file_encoding if profile else "auto"
    csv_delimiter = profile.csv_delimiter if profile else "auto"
    sheet_name = (profile.sheet_name or "") if profile else ""

    token = uuid.uuid4().hex
    stored_filename = f"{token}{ext}"
    file_path = _get_staging_dir() / stored_filename
    file_storage.save(file_path)

    try:
        parsed = _read_tabular_file(
            file_path,
            ext,
            file_encoding=file_encoding,
            csv_delimiter=csv_delimiter,
            skip_rows=skip_rows,
            sheet_name=sheet_name or None,
        )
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
            "profile_id": profile.id if profile else None,
            "wallet_id": profile.default_wallet_id if profile else None,
            "batch_name": "",
            "file_encoding": file_encoding,
            "csv_delimiter": csv_delimiter,
            "skip_rows": skip_rows,
            "sheet_name": parsed["active_sheet"] or sheet_name,
            "date_format": profile.date_format if profile else "auto",
            "amount_mode": profile.amount_mode if profile else "signed",
            "invert_sign": bool(profile.invert_sign) if profile else False,
            "match_window_days": (
                profile.match_window_days
                if (profile and profile.match_window_days is not None)
                else DEFAULT_MATCH_WINDOW_DAYS
            ),
            "mapping": json.loads(profile.column_mapping_json or "{}") if profile else {},
        },
        "preview": None,
    }
    _save_staged_meta(token, meta)
    return meta


def reload_staged_bank_headers(
    token: str,
    *,
    file_encoding: str = "auto",
    csv_delimiter: str = "auto",
    skip_rows: int = 0,
    sheet_name: str | None = None,
    wallet_id: int | None = None,
    profile_id: int | None = None,
    date_format: str = "auto",
    amount_mode: str = "signed",
    invert_sign: bool = False,
    match_window_days: int = DEFAULT_MATCH_WINDOW_DAYS,
    mapping: dict[str, str] | None = None,
) -> dict:
    """Re-parse a staged bank file's headers and first 5 rows after changing header row, sheet, delimiter, or encoding."""
    meta = _load_staged_meta(token)
    file_path = _get_staging_dir() / meta["stored_filename"]
    if not file_path.is_file():
        raise BankImportError("Staged file no longer exists. Please upload again.")

    clean_skip = max(0, int(skip_rows or 0))
    parsed = _read_tabular_file(
        file_path,
        meta["file_ext"],
        file_encoding=file_encoding,
        csv_delimiter=csv_delimiter,
        skip_rows=clean_skip,
        sheet_name=sheet_name or None,
    )

    meta["detected_encoding"] = parsed["detected_encoding"]
    meta["detected_delimiter"] = parsed["detected_delimiter"]
    meta["sheet_names"] = parsed["sheet_names"]
    meta["active_sheet"] = parsed["active_sheet"]
    meta["headers"] = parsed["headers"]
    meta["sample_rows"] = [
        [("" if c is None else str(c)) for c in row[: len(parsed["headers"])]]
        for row in parsed["rows"][:5]
    ]
    meta["total_data_rows"] = len(parsed["rows"])

    prev_cfg = meta.get("config") or {}
    meta["config"] = {
        "profile_id": profile_id if profile_id is not None else prev_cfg.get("profile_id"),
        "wallet_id": wallet_id if wallet_id is not None else prev_cfg.get("wallet_id"),
        "batch_name": prev_cfg.get("batch_name", ""),
        "file_encoding": file_encoding,
        "csv_delimiter": csv_delimiter,
        "skip_rows": clean_skip,
        "sheet_name": parsed["active_sheet"] or (sheet_name or ""),
        "date_format": date_format or "auto",
        "amount_mode": "debit_credit" if amount_mode == "debit_credit" else "signed",
        "invert_sign": bool(invert_sign),
        "match_window_days": max(0, min(30, int(match_window_days if match_window_days is not None else DEFAULT_MATCH_WINDOW_DAYS))),
        "mapping": mapping if mapping is not None else (prev_cfg.get("mapping") or {}),
    }
    meta["preview"] = None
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
    s = s.replace("\xa0", "").replace("\u202f", "").replace(" ", "")
    s = re.sub(r"(?i)(HUF|EUR|USD|RON|GBP|CHF|Ft|€|\$|£)", "", s).strip()
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]

    if not s:
        return Decimal("0.00")

    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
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
# PROFILE CRUD & DRY-RUN PREVIEW WITH RECONCILIATION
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
    match_window_days: int = DEFAULT_MATCH_WINDOW_DAYS,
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
    clean_window = max(0, min(30, int(match_window_days if match_window_days is not None else DEFAULT_MATCH_WINDOW_DAYS)))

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
        profile.match_window_days = clean_window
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
            match_window_days=clean_window,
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


def _find_best_reconciliation_candidate(
    candidates: list[Transaction],
    claimed_ids: set[int],
    *,
    wallet_id: int,
    txn_date: date,
    txn_type: str,
    abs_amt: Decimal,
    curr_code: str,
    resolved_payee: Payee | None,
    raw_payee_name: str,
    description: str,
    match_window_days: int,
) -> tuple[Transaction | None, str, int]:
    """Find best unreconciled existing transaction in `wallet_id` matching type, exact amount, and ±date window."""
    best_cand: Transaction | None = None
    best_score = -10_000
    best_conf = "MEDIUM"
    best_day_diff = 0

    bp_low = raw_payee_name.strip().lower()
    desc_low = description.strip().lower()

    for cand in candidates:
        if cand.id in claimed_ids:
            continue
        if cand.transaction_type != txn_type:
            continue
        if txn_type == "EXPENSE" and cand.source_wallet_id != wallet_id:
            continue
        if txn_type == "INCOME" and cand.target_wallet_id != wallet_id:
            continue

        day_diff = abs((cand.transaction_date - txn_date).days)
        if day_diff > match_window_days:
            continue

        cand_wallet_amt = (
            Decimal(str(cand.wallet_amount)).quantize(Decimal("0.01"))
            if cand.wallet_amount is not None
            else Decimal(str(cand.total_amount)).quantize(Decimal("0.01"))
        )
        cand_total_amt = Decimal(str(cand.total_amount)).quantize(Decimal("0.01"))
        amt_matches = (cand_wallet_amt == abs_amt) or (
            cand.currency_code == curr_code and cand_total_amt == abs_amt
        )
        if not amt_matches:
            continue

        payee_matches = False
        if resolved_payee is not None and cand.payee_id == resolved_payee.id:
            payee_matches = True
        elif cand.payee and cand.payee.name:
            cp_low = cand.payee.name.strip().lower()
            if len(cp_low) >= 3 and (
                (bp_low and (cp_low in bp_low or bp_low in cp_low))
                or (desc_low and cp_low in desc_low)
            ):
                payee_matches = True

        score = (100 if payee_matches else 0) - (day_diff * 5) + (10 if cand.splits else 0)
        if score > best_score:
            best_score = score
            best_cand = cand
            best_conf = "HIGH" if payee_matches else "MEDIUM"
            best_day_diff = day_diff

    return best_cand, best_conf, best_day_diff


def _parse_rows_with_config(meta: dict, config: dict) -> dict:
    """Parse all rows from a staged file using `config` and classify as NEW / POSSIBLE_MATCH / DUPLICATE / ERROR."""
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
    raw_window = config.get("match_window_days", DEFAULT_MATCH_WINDOW_DAYS)
    match_window_days = max(0, min(30, int(raw_window if raw_window not in (None, "") else DEFAULT_MATCH_WINDOW_DAYS)))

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

    # Preload existing refs, payees, learned aliases, categories, currencies, and unreconciled candidates
    existing_refs = set(
        db.session.scalars(
            db.select(Transaction.external_ref).filter(Transaction.external_ref.is_not(None))
        ).all()
    )
    existing_payees = {
        normalize_payee_alias(p.name): p
        for p in db.session.scalars(db.select(Payee)).all()
    }
    alias_to_payee: dict[str, Payee] = {}
    for al in db.session.scalars(db.select(PayeeAlias)).all():
        if al.payee is not None:
            alias_to_payee[al.normalized_alias] = al.payee

    existing_cats = {
        c.name.strip().lower(): c
        for c in db.session.scalars(db.select(FinanceCategory)).all()
    }
    valid_currencies = set(db.session.scalars(db.select(Currency.code)).all())

    reconcile_candidates = db.session.scalars(
        db.select(Transaction)
        .filter(
            Transaction.external_ref.is_(None),
            Transaction.transaction_type.in_(("EXPENSE", "INCOME")),
            db.or_(
                Transaction.source_wallet_id == wallet.id,
                Transaction.target_wallet_id == wallet.id,
            ),
        )
        .order_by(Transaction.transaction_date.desc(), Transaction.id.desc())
    ).all()

    def _cell(row: list, logical_key: str):
        col_name = mapping.get(logical_key, "")
        if not col_name or col_name not in header_idx:
            return None
        idx = header_idx[col_name]
        return row[idx] if idx < len(row) else None

    occurrence_counter: dict[tuple, int] = {}
    seen_refs_in_file: set[str] = set()
    claimed_candidate_ids: set[int] = set()
    parsed_items: list[dict] = []
    new_payees: set[str] = set()
    new_categories: set[str] = set()
    period_from: date | None = None
    period_to: date | None = None

    counts = {"total": 0, "new": 0, "match": 0, "duplicate": 0, "error": 0}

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

            raw_payee_name = str(_cell(row, "payee") or "").strip()[:120]
            cat_name = str(_cell(row, "category") or "").strip()[:100]
            desc_1 = str(_cell(row, "description") or "").strip()
            desc_2 = str(_cell(row, "description_extra") or "").strip()
            description = " — ".join([x for x in (desc_1, desc_2) if x])[:255]

            # Resolve payee via canonical name first, then learned PayeeAlias
            norm_payee = normalize_payee_alias(raw_payee_name)
            resolved_payee = existing_payees.get(norm_payee)
            payee_via_alias = False
            if resolved_payee is None and norm_payee:
                resolved_payee = alias_to_payee.get(norm_payee)
                if resolved_payee is not None:
                    payee_via_alias = True

            display_payee_name = resolved_payee.name if resolved_payee else raw_payee_name

            raw_ext_ref = str(_cell(row, "external_ref") or "").strip()[:120]
            if raw_ext_ref:
                ext_ref = f"ext:{wallet.id}:{raw_ext_ref}"[:128]
            else:
                occ_key = (
                    txn_date.isoformat(),
                    txn_type,
                    f"{abs_amt:.2f}",
                    curr_code,
                    raw_payee_name.lower(),
                    description.lower(),
                )
                occ_idx = occurrence_counter.get(occ_key, 0) + 1
                occurrence_counter[occ_key] = occ_idx
                ext_ref = _build_row_fingerprint(
                    wallet.id, txn_date, txn_type, abs_amt, curr_code, raw_payee_name, description, occ_idx
                )

            is_dup = (ext_ref in existing_refs) or (ext_ref in seen_refs_in_file)
            seen_refs_in_file.add(ext_ref)

            if period_from is None or txn_date < period_from:
                period_from = txn_date
            if period_to is None or txn_date > period_to:
                period_to = txn_date

            payee_is_new = bool(raw_payee_name) and (resolved_payee is None)
            cat_is_new = bool(cat_name) and (cat_name.lower() not in existing_cats)
            resolved_cat = existing_cats.get(cat_name.lower()) if cat_name else None
            cat_from_payee_default = False
            if resolved_cat is None and not cat_name and resolved_payee and resolved_payee.default_category_id:
                resolved_cat = resolved_payee.default_category
                cat_from_payee_default = resolved_cat is not None

            matched_txn_info = None
            match_confidence = ""

            if is_dup:
                counts["duplicate"] += 1
                row_status = "DUPLICATE"
            else:
                cand, conf, day_diff = _find_best_reconciliation_candidate(
                    reconcile_candidates,
                    claimed_candidate_ids,
                    wallet_id=wallet.id,
                    txn_date=txn_date,
                    txn_type=txn_type,
                    abs_amt=abs_amt,
                    curr_code=curr_code,
                    resolved_payee=resolved_payee,
                    raw_payee_name=raw_payee_name,
                    description=description,
                    match_window_days=match_window_days,
                )
                if cand is not None:
                    claimed_candidate_ids.add(cand.id)
                    counts["match"] += 1
                    row_status = "POSSIBLE_MATCH"
                    match_confidence = conf
                    splits_lbl = ", ".join(
                        f"{sp.category.name}: {sp.amount}" for sp in cand.splits if sp.category
                    )
                    matched_txn_info = {
                        "id": cand.id,
                        "transaction_date": cand.transaction_date.isoformat(),
                        "total_amount": f"{Decimal(str(cand.total_amount)):.2f}",
                        "currency_code": cand.currency_code,
                        "payee_name": cand.payee.name if cand.payee else "",
                        "splits_summary": splits_lbl,
                        "description": cand.description or "",
                        "is_pending_review": bool(cand.is_pending_review),
                        "day_diff": day_diff,
                    }
                else:
                    counts["new"] += 1
                    row_status = "NEW"
                    if payee_is_new:
                        new_payees.add(raw_payee_name)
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
                    "raw_payee_name": raw_payee_name,
                    "payee_name": display_payee_name,
                    "resolved_payee_id": resolved_payee.id if resolved_payee else None,
                    "payee_via_alias": payee_via_alias,
                    "payee_is_new": payee_is_new,
                    "category_name": cat_name,
                    "category_is_new": cat_is_new,
                    "resolved_category_id": resolved_cat.id if resolved_cat else None,
                    "category_from_payee_default": cat_from_payee_default,

                    "description": description,
                    "external_ref": ext_ref,
                    "match_confidence": match_confidence,
                    "matched_txn": matched_txn_info,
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
                    "raw_payee_name": "",
                    "payee_name": "",
                    "resolved_payee_id": None,
                    "payee_via_alias": False,
                    "payee_is_new": False,
                    "category_name": "",
                    "category_is_new": False,
                    "resolved_category_id": None,
                    "category_from_payee_default": False,
                    "description": "",
                    "external_ref": "",
                    "match_confidence": "",
                    "matched_txn": None,
                }
            )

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

    # Always include all POSSIBLE_MATCH rows in preview + up to 50 other rows so user can inspect every match
    match_rows = [r for r in result["parsed_items"] if r["status"] == "POSSIBLE_MATCH"]
    other_rows = [r for r in result["parsed_items"] if r["status"] != "POSSIBLE_MATCH"][:200]
    visible_rows = sorted(match_rows + other_rows, key=lambda r: r["row_num"])

    meta["preview"] = {
        "counts": result["counts"],
        "period_from": result["period_from"],
        "period_to": result["period_to"],
        "suggested_batch_name": result["suggested_batch_name"],
        "new_payees": result["new_payees"],
        "new_categories": result["new_categories"],
        "has_category_column": bool((config.get("mapping") or {}).get("category")),
        "total_visible": len(visible_rows),
        "sample_parsed": visible_rows,
    }
    _save_staged_meta(token, meta)
    return meta


def execute_staged_bank_import(
    token: str,
    batch_name_override: str | None = None,
    *,
    row_actions: dict[int, str] | None = None,
    row_overrides: dict[int, dict] | None = None,
    learn_aliases: bool = True,
    approve_reconciled_pending: bool = True,
) -> BankImportBatch:
    """Commit NEW rows as pending Transactions and apply user decisions (reconcile / import_new / skip) on POSSIBLE_MATCH rows."""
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

    actions = row_actions or {}
    overrides = row_overrides or {}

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
        rows_reconciled=0,
        rows_skipped_duplicate=result["counts"]["duplicate"],
        rows_skipped_error=result["counts"]["error"],
        new_payees_count=0,
        new_categories_count=0,
        imported_by_id=user_id,
    )
    db.session.add(batch)
    db.session.flush()

    payee_cache = {
        normalize_payee_alias(p.name): p
        for p in db.session.scalars(db.select(Payee)).all()
    }
    alias_cache = {
        al.normalized_alias: al.payee
        for al in db.session.scalars(db.select(PayeeAlias)).all()
        if al.payee is not None
    }
    cat_cache = {
        c.name.strip().lower(): c
        for c in db.session.scalars(db.select(FinanceCategory)).all()
    }

    imported_count = 0
    reconciled_count = 0
    extra_skipped = 0
    created_payees = 0
    created_cats = 0
    now_utc = datetime.now(timezone.utc)

    for item in result["parsed_items"]:
        st = item["status"]
        rnum = item["row_num"]

        if st == "POSSIBLE_MATCH":
            decision = (actions.get(rnum) or "reconcile").strip().lower()
            if decision == "skip":
                extra_skipped += 1
                continue
            if decision == "reconcile":
                match_info = item.get("matched_txn") or {}
                cand_id = match_info.get("id")
                cand = db.session.get(Transaction, cand_id) if cand_id else None
                if cand is not None and cand.external_ref is None:
                    cand.external_ref = item["external_ref"]
                    cand.reconciled_batch_id = batch.id
                    cand.reconciled_at = now_utc
                    if approve_reconciled_pending and cand.is_pending_review and cand.splits:
                        cand.is_pending_review = False
                    if learn_aliases and item["raw_payee_name"] and cand.payee_id:
                        alias_obj, _created = upsert_payee_alias(item["raw_payee_name"], cand.payee_id, commit=False)
                        if alias_obj is not None and cand.payee is not None:
                            alias_cache[alias_obj.normalized_alias] = cand.payee
                    reconciled_count += 1
                    continue
                # Fallback if candidate disappeared concurrently: import as new
                decision = "import_new"
            if decision != "import_new":
                extra_skipped += 1
                continue
        elif st == "NEW":
            if (actions.get(rnum) or "import_new").strip().lower() == "skip":
                extra_skipped += 1
                continue
        else:
            continue

        # Create a new pending transaction (for NEW or POSSIBLE_MATCH -> import_new)
        txn_type = item["transaction_type"]
        abs_amt = Decimal(item["amount"])
        txn_date = date.fromisoformat(item["transaction_date"])
        curr_code = item["currency_code"]
        ov = overrides.get(rnum)

        # 1. Resolve Payee (UI override > canonical/alias lookup > new pending payee)
        payee_obj = None
        if ov is not None and ("payee_id" in ov or "payee_text" in ov):
            if ov.get("payee_id"):
                payee_obj = db.session.get(Payee, int(ov["payee_id"]))
            else:
                typed_payee = (ov.get("payee_text") or "").strip()[:120]
                if typed_payee:
                    norm_typed = normalize_payee_alias(typed_payee)
                    payee_obj = payee_cache.get(norm_typed) or alias_cache.get(norm_typed)
                    if payee_obj is None:
                        payee_obj = Payee(
                            name=typed_payee,
                            category_type="EMPLOYER" if txn_type == "INCOME" else "MERCHANT",
                            is_active=True,
                            is_pending_review=True,
                            created_by_id=user_id,
                        )
                        db.session.add(payee_obj)
                        db.session.flush()
                        payee_cache[norm_typed] = payee_obj
                        created_payees += 1

            # Learn bank string -> chosen/renamed Payee as a PayeeAlias for future imports
            if learn_aliases and payee_obj is not None and item["raw_payee_name"]:
                alias_obj, _created = upsert_payee_alias(item["raw_payee_name"], payee_obj.id, commit=False)
                if alias_obj is not None:
                    alias_cache[alias_obj.normalized_alias] = payee_obj
        elif item["raw_payee_name"]:
            norm_key = normalize_payee_alias(item["raw_payee_name"])
            payee_obj = payee_cache.get(norm_key) or alias_cache.get(norm_key)
            if payee_obj is None:
                payee_obj = Payee(
                    name=item["raw_payee_name"][:120],
                    category_type="EMPLOYER" if txn_type == "INCOME" else "MERCHANT",
                    is_active=True,
                    is_pending_review=True,
                    created_by_id=user_id,
                )
                db.session.add(payee_obj)
                db.session.flush()
                payee_cache[norm_key] = payee_obj
                created_payees += 1

        # 2. Resolve Finance Category (UI override > mapped column > payee default category)
        cat_obj = None
        if ov is not None and ("category_id" in ov or "category_text" in ov):
            if ov.get("category_id"):
                cat_obj = db.session.get(FinanceCategory, int(ov["category_id"]))
            else:
                typed_cat = (ov.get("category_text") or "").strip()[:100]
                if typed_cat:
                    ckey = typed_cat.lower()
                    cat_obj = cat_cache.get(ckey)
                    if cat_obj is None:
                        cat_obj = FinanceCategory(
                            name=typed_cat,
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
        elif item["category_name"]:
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
    batch.rows_reconciled = reconciled_count
    batch.rows_skipped_duplicate = result["counts"]["duplicate"] + extra_skipped
    batch.new_payees_count = created_payees
    batch.new_categories_count = created_cats
    db.session.commit()

    discard_staged_import(token)
    return batch


def rollback_bank_import_batch(batch_id: int) -> dict:
    """Safely roll back a batch: delete newly imported transactions, and ONLY unlink (never delete) reconciled manual/checkout transactions."""
    batch = db.session.get(BankImportBatch, batch_id)
    if not batch:
        raise BankImportError("Bank import batch not found.")

    batch_name = batch.batch_name

    # 1. Delete transactions created by this batch
    imported_txns = db.session.scalars(
        db.select(Transaction).filter_by(import_batch_id=batch.id)
    ).all()
    deleted_txns = len(imported_txns)
    for txn in imported_txns:
        db.session.delete(txn)

    # 2. Unlink (preserve!) manual/checkout transactions reconciled by this batch
    reconciled_txns = db.session.scalars(
        db.select(Transaction).filter_by(reconciled_batch_id=batch.id)
    ).all()
    unreconciled_txns = len(reconciled_txns)
    for rtxn in reconciled_txns:
        rtxn.external_ref = None
        rtxn.reconciled_batch_id = None
        rtxn.reconciled_at = None

    db.session.delete(batch)
    db.session.commit()
    return {
        "batch_name": batch_name,
        "deleted_transactions": deleted_txns,
        "unreconciled_transactions": unreconciled_txns,
    }
