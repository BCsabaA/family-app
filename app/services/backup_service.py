"""Backup & Restore service: selective CSV+ZIP export, 2-step dry-run inspection, transactional Merge/Replace import, circular FK handling, and PostgreSQL sequence sync (v9.9.0)."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import io
import json
from pathlib import Path
import re
import time
import uuid
import zipfile
from flask import current_app
from sqlalchemy import Boolean, Date, DateTime, Float, Integer, Numeric, String, Text, func, select, text
from app.extensions import db
from app.services.attachment_service import get_attachments_storage_dir
from app.services.document_service import get_documents_storage_dir
from app.services.note_service import get_notes_storage_dir

BACKUP_FORMAT_VERSION = 1
STAGING_TTL_SECONDS = 2 * 60 * 60  # Clean up unconfirmed staged ZIPs after 2 hours

# Circular / nullable preference FK columns on core_users deferred to Phase 2 during import
USER_DEFERRED_FK_COLS: tuple[str, ...] = (
    "default_wallet_id",
    "default_project_id",
    "default_shopping_list_id",
    "default_bin_id",
    "default_payee_id",
    "default_category_id",
    "default_country_code",
    "default_currency_code",
)

TABLE_GROUPS: list[tuple[str, str, str]] = [
    ("core", "Core, Users & System", "bi-shield-lock-fill"),
    ("inventory", "Home Inventory", "bi-box-seam-fill"),
    ("shopping", "Shopping & Stores", "bi-cart-check-fill"),
    ("finance", "Family Finance", "bi-wallet2"),
    ("tasks", "Projects & Tasks", "bi-kanban-fill"),
    ("notes", "Family Notes", "bi-journal-richtext"),
    ("documents", "Documents Vault", "bi-file-earmark-lock2-fill"),
    ("calendar", "Family Calendar", "bi-calendar3"),
    ("weather", "Weather", "bi-cloud-sun-fill"),
]


@dataclass(frozen=True)
class TableSpec:
    """Declarative metadata for a single exportable/importable database table."""

    name: str
    group: str
    label: str
    is_master_data: bool = False
    default_selected: bool = True
    natural_keys: tuple[tuple[str, ...], ...] = ()


# Canonical topological order (parents before children; core_users circular FKs handled in Phase 2)
TABLE_CATALOG: list[TableSpec] = [
    # --- Core, Users & System ---
    TableSpec("core_users", "core", "Users & Preferences", is_master_data=False, natural_keys=(("username",),)),
    TableSpec("core_settings", "core", "System Settings", is_master_data=True, natural_keys=(("key",),)),
    TableSpec("core_applications", "core", "Applications Registry", is_master_data=True, natural_keys=(("slug",),)),
    TableSpec("core_permissions", "core", "User Permissions (RBAC)", is_master_data=False, natural_keys=(("user_id", "app_id"),)),
    TableSpec("core_user_bookmarks", "core", "Desktop Bookmarks", is_master_data=False),
    TableSpec("core_currencies", "core", "Currencies", is_master_data=True, natural_keys=(("code",),)),
    TableSpec("core_countries", "core", "Countries", is_master_data=True, natural_keys=(("code",), ("name",))),
    TableSpec("core_tags", "core", "Global Tags", is_master_data=True, natural_keys=(("slug",), ("name",))),
    TableSpec("core_attachments", "core", "Attachments Metadata", is_master_data=False, natural_keys=(("stored_filename",),)),
    # --- Home Inventory ---
    TableSpec("inv_units", "inventory", "Units of Measure", is_master_data=True, natural_keys=(("code",),)),
    TableSpec("inv_categories", "inventory", "Inventory Categories", is_master_data=True, natural_keys=(("name",),)),
    TableSpec("inv_locations", "inventory", "Storage Locations", is_master_data=True, natural_keys=(("code",), ("name",))),
    TableSpec("inv_bins", "inventory", "Storage Bins", is_master_data=True, natural_keys=(("location_id", "name"),)),
    TableSpec("inv_items", "inventory", "Unified Catalog Items", is_master_data=True, natural_keys=(("sku",),)),
    TableSpec("inv_item_units", "inventory", "Item Alternative Units", is_master_data=True, natural_keys=(("item_id", "unit_id"),)),
    TableSpec("inv_item_barcodes", "inventory", "Item Barcodes", is_master_data=True, natural_keys=(("barcode",),)),
    TableSpec("inv_batches", "inventory", "Active Stock Batches", is_master_data=False),
    TableSpec("inv_transactions", "inventory", "Stock Transaction Log", is_master_data=False),
    TableSpec("inv_stocktakes", "inventory", "Bin Stocktake Sessions", is_master_data=False),
    TableSpec("inv_stocktake_lines", "inventory", "Bin Stocktake Lines", is_master_data=False),
    # --- Shopping Stores & Aisle Routing ---
    TableSpec("core_stores", "shopping", "Stores", is_master_data=True, natural_keys=(("code",),)),
    TableSpec("core_store_tags", "shopping", "Store Tags (M:N)", is_master_data=True),
    TableSpec("shop_store_categories", "shopping", "Store Aisle Routing", is_master_data=True, natural_keys=(("store_id", "category_id"),)),
    # --- Family Finance ---
    TableSpec("fin_categories", "finance", "Finance Categories", is_master_data=True, natural_keys=(("name",),)),
    TableSpec("fin_wallets", "finance", "Wallets / Pockets", is_master_data=True),
    TableSpec("fin_payees", "finance", "Payees / Partners", is_master_data=True, natural_keys=(("name",),)),
    TableSpec("fin_payee_aliases", "finance", "Payee Bank Aliases", is_master_data=True, natural_keys=(("normalized_alias",),)),

    TableSpec("fin_monthly_budgets", "finance", "Monthly Budgets", is_master_data=False, natural_keys=(("year_month",),)),
    TableSpec("fin_budget_lines", "finance", "Monthly Budget Lines", is_master_data=False, natural_keys=(("budget_id", "category_id"),)),
    TableSpec("fin_bank_import_profiles", "finance", "Bank Import Profiles", is_master_data=True, natural_keys=(("name",),)),
    TableSpec("fin_bank_import_batches", "finance", "Bank Import Batches", is_master_data=False),
    TableSpec("fin_transactions", "finance", "Finance Transactions", is_master_data=False),
    TableSpec("fin_transaction_tags", "finance", "Transaction Tags (M:N)", is_master_data=False),
    TableSpec("fin_transaction_splits", "finance", "Transaction Splits", is_master_data=False),
    TableSpec("fin_recurring_transactions", "finance", "Recurring Templates", is_master_data=False),
    # --- Shopping Lists & Online Orders ---
    TableSpec("shop_lists", "shopping", "Shopping Lists", is_master_data=False),
    TableSpec("shop_list_tags", "shopping", "Shopping List Tags (M:N)", is_master_data=False),
    TableSpec("shop_online_orders", "shopping", "Online Orders", is_master_data=False),
    TableSpec("shop_list_items", "shopping", "Shopping List Items", is_master_data=False),
    TableSpec("shop_item_tags", "shopping", "Shopping Item Tags (M:N)", is_master_data=False),
    # --- Projects, Notes, Documents, Tasks, Calendar (ordered by cross-module FKs) ---
    TableSpec("task_projects", "tasks", "Projects", is_master_data=True, natural_keys=(("code",), ("name",))),
    TableSpec("task_project_tags", "tasks", "Project Tags (M:N)", is_master_data=True),
    TableSpec("note_items", "notes", "Family Notes Metadata", is_master_data=False, natural_keys=(("filename",),)),
    TableSpec("note_tags", "notes", "Note Tags (M:N)", is_master_data=False),
    TableSpec("doc_types", "documents", "Document Types", is_master_data=True, natural_keys=(("name",),)),
    TableSpec("doc_records", "documents", "Documents Vault Records", is_master_data=False),
    TableSpec("doc_record_tags", "documents", "Document Tags (M:N)", is_master_data=False),
    TableSpec("doc_files", "documents", "Document Files Metadata", is_master_data=False, natural_keys=(("stored_filename",),)),
    TableSpec("task_items", "tasks", "Tasks", is_master_data=False),
    TableSpec("task_item_tags", "tasks", "Task Tags (M:N)", is_master_data=False),
    TableSpec("task_subtasks", "tasks", "Task Checklist Subtasks", is_master_data=False),
    TableSpec("cal_categories", "calendar", "Calendar Categories", is_master_data=True, natural_keys=(("name",),)),
    TableSpec("cal_events", "calendar", "Calendar Events", is_master_data=False),
    TableSpec("cal_event_tags", "calendar", "Calendar Event Tags (M:N)", is_master_data=False),
    TableSpec("cal_event_participants", "calendar", "Calendar Participants (M:N)", is_master_data=False),
    # --- Weather ---
    TableSpec("weather_search_history", "weather", "Weather Search History", is_master_data=False),
    TableSpec("weather_cache", "weather", "Weather API Cache (Optional)", is_master_data=False, default_selected=False, natural_keys=(("cache_key",),)),
]

TABLE_SPEC_MAP: dict[str, TableSpec] = {spec.name: spec for spec in TABLE_CATALOG}
TABLE_ORDER_INDEX: dict[str, int] = {spec.name: idx for idx, spec in enumerate(TABLE_CATALOG)}

FILE_BUNDLES: list[dict[str, str]] = [
    {
        "key": "attachments",
        "label": "General Attachments",
        "description": "Receipts, product photos, and task/project attachments",
        "icon": "bi-paperclip",
    },
    {
        "key": "documents",
        "label": "Documents Vault Files",
        "description": "Official PDF/image scans and helper document attachments",
        "icon": "bi-file-earmark-lock2",
    },
    {
        "key": "notes",
        "label": "Family Notes (.md Files)",
        "description": "Physical Markdown note files stored on disk",
        "icon": "bi-journal-text",
    },
]
FILE_BUNDLE_KEYS = {b["key"] for b in FILE_BUNDLES}


class BackupServiceError(ValueError):
    """Domain or validation error raised during backup export or import."""


def format_human_size(num_bytes: int) -> str:
    """Format a byte count into a human-readable string (B, KB, MB, GB)."""
    size = float(max(0, int(num_bytes)))
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            return f"{int(size)} B" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{num_bytes} B"


def _get_bundle_dir(bundle_key: str) -> Path:
    if bundle_key == "attachments":
        return get_attachments_storage_dir()
    if bundle_key == "documents":
        return get_documents_storage_dir()
    if bundle_key == "notes":
        return get_notes_storage_dir()
    raise BackupServiceError(f"Unknown file bundle: {bundle_key}")


def _get_staging_dir() -> Path:
    base = Path(current_app.instance_path) / "backup_staging"
    base.mkdir(parents=True, exist_ok=True)
    return base


def cleanup_stale_staged_backups() -> None:
    """Remove unconfirmed staged backup files older than STAGING_TTL_SECONDS."""
    staging = _get_staging_dir()
    cutoff = time.time() - STAGING_TTL_SECONDS
    for path in staging.glob("*.zip"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
        except OSError:
            pass


def get_table_dependencies() -> dict[str, list[str]]:
    """Compute direct parent table dependencies from SQLAlchemy ForeignKeys (excluding core_users circular FKs)."""
    deps: dict[str, list[str]] = {}
    for spec in TABLE_CATALOG:
        table = db.metadata.tables.get(spec.name)
        if table is None:
            deps[spec.name] = []
            continue
        parents: set[str] = set()
        for fk in table.foreign_keys:
            if spec.name == "core_users" and fk.parent.name in USER_DEFERRED_FK_COLS:
                continue
            target_table = fk.column.table.name
            if target_table != spec.name and target_table in TABLE_SPEC_MAP:
                parents.add(target_table)
        deps[spec.name] = sorted(parents, key=lambda n: TABLE_ORDER_INDEX.get(n, 999))
    return deps


def get_backup_overview() -> dict:
    """Return grouped table metadata with live row counts, FK dependency map, and file bundle stats."""
    deps_map = get_table_dependencies()
    grouped_tables: list[dict] = []

    for group_key, group_label, group_icon in TABLE_GROUPS:
        items = []
        for spec in TABLE_CATALOG:
            if spec.group != group_key:
                continue
            table = db.metadata.tables.get(spec.name)
            if table is None:
                continue
            try:
                row_count = db.session.scalar(select(func.count()).select_from(table)) or 0
            except Exception:
                db.session.rollback()
                row_count = 0
            items.append(
                {
                    "name": spec.name,
                    "label": spec.label,
                    "row_count": int(row_count),
                    "is_master_data": spec.is_master_data,
                    "default_selected": spec.default_selected,
                    "depends_on": deps_map.get(spec.name, []),
                    "columns": [c.name for c in table.columns],
                }
            )
        if items:
            grouped_tables.append(
                {
                    "key": group_key,
                    "label": group_label,
                    "icon": group_icon,
                    "tables": items,
                }
            )

    bundle_stats = []
    for b in FILE_BUNDLES:
        b_dir = _get_bundle_dir(b["key"])
        f_count = 0
        f_bytes = 0
        if b_dir.exists():
            for fp in b_dir.rglob("*"):
                if fp.is_file():
                    f_count += 1
                    try:
                        f_bytes += fp.stat().st_size
                    except OSError:
                        pass
        bundle_stats.append(
            {
                **b,
                "file_count": f_count,
                "total_bytes": f_bytes,
                "human_size": format_human_size(f_bytes),
            }
        )

    return {
        "groups": grouped_tables,
        "bundles": bundle_stats,
        "dependencies_map": deps_map,
    }


def _serialize_cell(val) -> str:
    if val is None:
        return ""
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, datetime):
        return val.isoformat()
    if isinstance(val, date):
        return val.isoformat()
    if isinstance(val, Decimal):
        return str(val)
    return str(val)


def _export_table_to_csv_bytes(table_name: str, headers_only: bool = False) -> tuple[bytes, int, list[str]]:
    """Serialize a single SQLAlchemy table to UTF-8 BOM semicolon-delimited CSV bytes."""
    table = db.metadata.tables.get(table_name)
    if table is None:
        raise BackupServiceError(f"Unknown table: {table_name}")

    col_names = [c.name for c in table.columns]
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", quoting=csv.QUOTE_MINIMAL, lineterminator="\n")
    writer.writerow(col_names)

    row_count = 0
    if not headers_only:
        pk_cols = list(table.primary_key.columns)
        stmt = select(table)
        if pk_cols:
            stmt = stmt.order_by(*pk_cols)
        for row_map in db.session.execute(stmt).mappings():
            writer.writerow([_serialize_cell(row_map.get(col)) for col in col_names])
            row_count += 1

    return buf.getvalue().encode("utf-8-sig"), row_count, col_names


def build_backup_zip(
    selected_tables: list[str] | None = None,
    selected_bundles: list[str] | None = None,
    headers_only: bool = False,
) -> tuple[io.BytesIO, dict]:
    """Create an in-memory ZIP archive containing selected CSV tables, file bundles, and manifest.json."""
    tables_req = [t for t in (selected_tables or []) if t in TABLE_SPEC_MAP and t in db.metadata.tables]
    tables_ordered = sorted(set(tables_req), key=lambda n: TABLE_ORDER_INDEX[n])
    bundles_ordered = [b["key"] for b in FILE_BUNDLES if b["key"] in set(selected_bundles or [])]

    if not tables_ordered and not bundles_ordered:
        raise BackupServiceError("Please select at least one table or file bundle to export.")

    manifest: dict = {
        "format_version": BACKUP_FORMAT_VERSION,
        "app_name": current_app.config.get("APP_NAME", "family-app"),
        "app_version": current_app.config.get("APP_VERSION", "unknown"),
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "csv_delimiter": ";",
        "csv_encoding": "utf-8-sig",
        "headers_only": bool(headers_only),
        "tables": [],
        "file_bundles": {},
    }

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx, tbl_name in enumerate(tables_ordered, start=1):
            csv_bytes, row_count, cols = _export_table_to_csv_bytes(tbl_name, headers_only=headers_only)
            arc_name = f"tables/{idx:02d}_{tbl_name}.csv"
            zf.writestr(arc_name, csv_bytes)
            manifest["tables"].append(
                {
                    "name": tbl_name,
                    "file": arc_name,
                    "row_count": row_count,
                    "columns": cols,
                }
            )

        if not headers_only:
            for bundle_key in bundles_ordered:
                b_dir = _get_bundle_dir(bundle_key)
                f_count = 0
                f_bytes = 0
                if b_dir.exists():
                    for fp in sorted(b_dir.rglob("*")):
                        if not fp.is_file():
                            continue
                        rel_posix = fp.relative_to(b_dir).as_posix()
                        arc_name = f"files/{bundle_key}/{rel_posix}"
                        zf.write(fp, arcname=arc_name)
                        f_count += 1
                        try:
                            f_bytes += fp.stat().st_size
                        except OSError:
                            pass
                manifest["file_bundles"][bundle_key] = {
                    "file_count": f_count,
                    "total_bytes": f_bytes,
                }

        zf.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8"))

    zip_buf.seek(0)
    return zip_buf, manifest


def _is_safe_zip_member(member_name: str) -> bool:
    """Validate a ZIP member path against Zip-Slip traversal and absolute paths."""
    if not member_name or "\\" in member_name:
        return False
    if member_name.startswith("/") or re.match(r"^[A-Za-z]:", member_name):
        return False
    parts = Path(member_name).parts
    if any(part in ("..", "") for part in parts):
        return False
    return True


def _match_csv_member_to_table(member_name: str) -> str | None:
    """Resolve a CSV path like 'tables/14_inv_items.csv' or 'inv_items.csv' to a known table name."""
    p = Path(member_name)
    if p.suffix.lower() != ".csv":
        return None
    if len(p.parts) > 2 or (len(p.parts) == 2 and p.parts[0] != "tables"):
        return None
    stem = re.sub(r"^\d+_", "", p.stem)
    if stem in TABLE_SPEC_MAP and stem in db.metadata.tables:
        return stem
    return None


def _read_csv_rows_from_zip(zf: zipfile.ZipFile, member_name: str) -> tuple[list[str], list[dict[str, str]]]:
    """Decode UTF-8/UTF-8-BOM semicolon CSV (auto-falling back to comma if single header contains commas)."""
    raw_bytes = zf.read(member_name)
    try:
        text_content = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise BackupServiceError(f"CSV '{member_name}' is not valid UTF-8: {exc}") from exc

    first_line = text_content.splitlines()[0] if text_content.splitlines() else ""
    delimiter = ";" if (";" in first_line or "," not in first_line) else ","

    reader = csv.DictReader(io.StringIO(text_content), delimiter=delimiter)
    headers = [h.strip() for h in (reader.fieldnames or []) if h and h.strip()]
    rows: list[dict[str, str]] = []
    for raw_row in reader:
        cleaned = {}
        has_any = False
        for k, v in raw_row.items():
            if k is None:
                continue
            key = k.strip()
            val = "" if v is None else v
            if val != "":
                has_any = True
            cleaned[key] = val
        if has_any:
            rows.append(cleaned)
    return headers, rows


def inspect_zip_file(zip_path: Path, token: str, original_filename: str = "") -> dict:
    """Inspect a staged backup ZIP without mutating the DB or disk (Dry-Run preview)."""
    if not zip_path.exists() or not zipfile.is_zipfile(zip_path):
        raise BackupServiceError("Uploaded file is not a valid ZIP archive.")

    warnings: list[str] = []
    manifest: dict | None = None
    discovered_tables: dict[str, dict] = {}
    discovered_bundles: dict[str, dict] = {}
    unrecognized_csvs: list[str] = []

    with zipfile.ZipFile(zip_path, mode="r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            if not _is_safe_zip_member(info.filename):
                raise BackupServiceError(f"Unsafe path detected inside ZIP archive: '{info.filename}'")

            if info.filename == "manifest.json":
                try:
                    manifest = json.loads(zf.read(info.filename).decode("utf-8"))
                except Exception:
                    warnings.append("manifest.json could not be parsed; continuing via direct CSV inspection.")
                continue

            if info.filename.startswith("files/"):
                parts = Path(info.filename).parts
                if len(parts) >= 3 and parts[1] in FILE_BUNDLE_KEYS:
                    b_key = parts[1]
                    b_entry = discovered_bundles.setdefault(
                        b_key, {"key": b_key, "file_count": 0, "total_bytes": 0}
                    )
                    b_entry["file_count"] += 1
                    b_entry["total_bytes"] += int(info.file_size or 0)
                continue

            tbl_name = _match_csv_member_to_table(info.filename)
            if tbl_name:
                headers, rows = _read_csv_rows_from_zip(zf, info.filename)
                table_obj = db.metadata.tables[tbl_name]
                valid_cols = {c.name for c in table_obj.columns}
                matched_cols = [h for h in headers if h in valid_cols]
                extra_cols = [h for h in headers if h not in valid_cols]
                missing_required = [
                    c.name
                    for c in table_obj.columns
                    if not c.nullable
                    and not c.primary_key
                    and c.default is None
                    and c.server_default is None
                    and c.name not in matched_cols
                ]
                if extra_cols:
                    warnings.append(
                        f"Table '{tbl_name}': unknown column(s) will be ignored ({', '.join(extra_cols)})."
                    )
                if missing_required:
                    warnings.append(
                        f"Table '{tbl_name}': missing required column(s) for new inserts ({', '.join(missing_required)})."
                    )
                spec = TABLE_SPEC_MAP[tbl_name]
                discovered_tables[tbl_name] = {
                    "name": tbl_name,
                    "label": spec.label,
                    "group": spec.group,
                    "file": info.filename,
                    "row_count": len(rows),
                    "matched_columns": matched_cols,
                    "extra_columns": extra_cols,
                    "missing_required": missing_required,
                }
            elif info.filename.lower().endswith(".csv"):
                unrecognized_csvs.append(info.filename)

    if unrecognized_csvs:
        warnings.append(f"Unrecognized CSV file(s) skipped: {', '.join(unrecognized_csvs)}")

    current_version = str(current_app.config.get("APP_VERSION", ""))
    source_version = str((manifest or {}).get("app_version") or "")
    version_mismatch = bool(source_version and current_version and source_version != current_version)
    if version_mismatch:
        warnings.append(
            f"Backup was created with v{source_version}, while this instance runs v{current_version}."
        )

    # Check parent dependencies for tables inside the ZIP
    deps_map = get_table_dependencies()
    zip_table_set = set(discovered_tables.keys())
    for tbl_name in sorted(zip_table_set, key=lambda n: TABLE_ORDER_INDEX[n]):
        for parent in deps_map.get(tbl_name, []):
            if parent in zip_table_set:
                continue
            parent_tbl = db.metadata.tables.get(parent)
            parent_count = db.session.scalar(select(func.count()).select_from(parent_tbl)) if parent_tbl is not None else 0
            if not parent_count:
                warnings.append(
                    f"Table '{tbl_name}' depends on '{parent}', which is absent from both the ZIP and the current database."
                )

    ordered_tables = [
        discovered_tables[name]
        for name in sorted(discovered_tables.keys(), key=lambda n: TABLE_ORDER_INDEX[n])
    ]
    bundle_meta_map = {b["key"]: b for b in FILE_BUNDLES}
    ordered_bundles = []
    for b in FILE_BUNDLES:
        if b["key"] in discovered_bundles:
            entry = discovered_bundles[b["key"]]
            ordered_bundles.append(
                {
                    **bundle_meta_map[b["key"]],
                    "file_count": entry["file_count"],
                    "total_bytes": entry["total_bytes"],
                    "human_size": format_human_size(entry["total_bytes"]),
                }
            )

    if not ordered_tables and not ordered_bundles:
        raise BackupServiceError("ZIP archive contains no recognized family-app tables or file bundles.")

    return {
        "token": token,
        "original_filename": original_filename or zip_path.name,
        "has_manifest": manifest is not None,
        "source_version": source_version or None,
        "current_version": current_version,
        "version_mismatch": version_mismatch,
        "exported_at": (manifest or {}).get("exported_at"),
        "headers_only": bool((manifest or {}).get("headers_only", False)),
        "tables": ordered_tables,
        "file_bundles": ordered_bundles,
        "warnings": warnings,
    }


def stage_uploaded_backup_zip(file_storage) -> dict:
    """Save an uploaded backup ZIP to staging, validate it, and return its dry-run inspection report."""
    cleanup_stale_staged_backups()
    if file_storage is None or not getattr(file_storage, "filename", ""):
        raise BackupServiceError("Please select a .zip backup file to upload.")

    token = uuid.uuid4().hex
    staging_path = _get_staging_dir() / f"{token}.zip"
    file_storage.save(staging_path)

    try:
        return inspect_zip_file(staging_path, token=token, original_filename=file_storage.filename)
    except Exception:
        staging_path.unlink(missing_ok=True)
        raise


def get_staged_preview(token: str) -> dict | None:
    """Re-inspect a previously staged ZIP by its hex token."""
    if not token or not re.fullmatch(r"[0-9a-f]{32}", token):
        return None
    staging_path = _get_staging_dir() / f"{token}.zip"
    if not staging_path.exists():
        return None
    try:
        return inspect_zip_file(staging_path, token=token)
    except BackupServiceError:
        return None


def discard_staged_backup(token: str) -> None:
    """Delete a staged ZIP file if it exists."""
    if token and re.fullmatch(r"[0-9a-f]{32}", token):
        (_get_staging_dir() / f"{token}.zip").unlink(missing_ok=True)


def _coerce_value(col, raw_value: str):
    """Convert a CSV string value into the appropriate Python value for a SQLAlchemy column."""
    if raw_value is None or raw_value == "":
        return None

    col_type = col.type
    if isinstance(col_type, Boolean):
        low = raw_value.strip().lower()
        if low in ("true", "1", "yes", "on", "t", "y"):
            return True
        if low in ("false", "0", "no", "off", "f", "n"):
            return False
        raise ValueError(f"Invalid boolean '{raw_value}' for column '{col.name}'")

    if isinstance(col_type, Integer):
        return int(raw_value.strip())

    if isinstance(col_type, Numeric):
        normalized = raw_value.strip().replace(" ", "").replace(",", ".")
        try:
            return Decimal(normalized)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid decimal '{raw_value}' for column '{col.name}'") from exc

    if isinstance(col_type, Float):
        return float(raw_value.strip().replace(",", "."))

    if isinstance(col_type, DateTime):
        s = raw_value.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if getattr(col_type, "timezone", False) and dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt

    if isinstance(col_type, Date):
        return date.fromisoformat(raw_value.strip()[:10])

    if isinstance(col_type, (String, Text)):
        return raw_value

    return raw_value


def _sync_postgres_sequences(table_names: list[str]) -> None:
    """Synchronize PostgreSQL serial sequences after explicit-ID inserts."""
    if db.engine.dialect.name != "postgresql":
        return
    for tbl_name in table_names:
        table = db.metadata.tables.get(tbl_name)
        if table is None or "id" not in table.c:
            continue
        if not isinstance(table.c["id"].type, Integer):
            continue
        max_id = db.session.scalar(select(func.max(table.c["id"]))) or 0
        seq_val = max(1, int(max_id))
        is_called = max_id > 0
        db.session.execute(
            text("SELECT setval(pg_get_serial_sequence(:tbl, 'id'), :val, :called)"),
            {"tbl": tbl_name, "val": seq_val, "called": is_called},
        )


def _find_existing_row(table, spec: TableSpec, row_dict: dict):
    """Find an existing DB row by full Primary Key or configured natural unique keys."""
    pk_cols = list(table.primary_key.columns)
    if pk_cols and all(row_dict.get(c.name) is not None for c in pk_cols):
        stmt = select(table)
        for c in pk_cols:
            stmt = stmt.where(c == row_dict[c.name])
        existing = db.session.execute(stmt).mappings().first()
        if existing is not None:
            return dict(existing)

    for nk_tuple in spec.natural_keys:
        if all(row_dict.get(col_name) not in (None, "") for col_name in nk_tuple):
            stmt = select(table)
            for col_name in nk_tuple:
                stmt = stmt.where(table.c[col_name] == row_dict[col_name])
            existing = db.session.execute(stmt).mappings().first()
            if existing is not None:
                return dict(existing)
    return None


def _extract_file_bundles(zf: zipfile.ZipFile, selected_bundles: list[str], overwrite_files: bool) -> tuple[int, int]:
    """Safely extract selected file bundles from ZIP with Zip-Slip containment verification."""
    restored = 0
    skipped = 0
    bundle_set = set(selected_bundles)

    for info in zf.infolist():
        if info.is_dir() or not info.filename.startswith("files/"):
            continue
        if not _is_safe_zip_member(info.filename):
            raise BackupServiceError(f"Unsafe file path in archive: '{info.filename}'")
        parts = Path(info.filename).parts
        if len(parts) < 3 or parts[1] not in bundle_set:
            continue

        bundle_key = parts[1]
        rel_subpath = Path(*parts[2:])
        dest_root = _get_bundle_dir(bundle_key).resolve()
        dest_path = (dest_root / rel_subpath).resolve()

        # Strict containment check against Zip-Slip
        try:
            dest_path.relative_to(dest_root)
        except ValueError as exc:
            raise BackupServiceError(f"Blocked Zip-Slip path: '{info.filename}'") from exc

        if dest_path.exists() and not overwrite_files:
            skipped += 1
            continue

        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(info, "r") as src, open(dest_path, "wb") as dst:
            dst.write(src.read())
        restored += 1

    return restored, skipped


def execute_staged_import(
    *,
    token: str,
    mode: str = "merge",
    selected_tables: list[str] | None = None,
    selected_bundles: list[str] | None = None,
    overwrite_files: bool = True,
    confirm_replace_users: bool = False,
) -> dict:
    """Execute a transactional import from a staged backup ZIP in 'merge' or 'replace' mode."""
    clean_mode = (mode or "merge").strip().lower()
    if clean_mode not in ("merge", "replace"):
        raise BackupServiceError("Import mode must be 'merge' or 'replace'.")

    if not token or not re.fullmatch(r"[0-9a-f]{32}", token):
        raise BackupServiceError("Invalid or expired backup staging token.")

    staging_path = _get_staging_dir() / f"{token}.zip"
    if not staging_path.exists() or not zipfile.is_zipfile(staging_path):
        raise BackupServiceError("Staged backup file has expired or cannot be found. Please upload again.")

    preview = inspect_zip_file(staging_path, token=token)
    available_table_files = {t["name"]: t["file"] for t in preview["tables"]}
    available_bundle_keys = {b["key"] for b in preview["file_bundles"]}

    tables_to_import = sorted(
        [t for t in (selected_tables or []) if t in available_table_files],
        key=lambda n: TABLE_ORDER_INDEX[n],
    )
    bundles_to_import = [b for b in (selected_bundles or []) if b in available_bundle_keys]

    if not tables_to_import and not bundles_to_import:
        raise BackupServiceError("Please select at least one table or file bundle to import.")

    if clean_mode == "replace" and "core_users" in tables_to_import and not confirm_replace_users:
        raise BackupServiceError(
            "Replacing the 'core_users' table requires explicit confirmation to prevent admin lockout."
        )

    rows_inserted = 0
    rows_updated = 0
    rows_deleted = 0
    deferred_user_fks: list[tuple[dict, dict]] = []  # (lookup_dict, deferred_values)

    with zipfile.ZipFile(staging_path, mode="r") as zf:
        # Pre-parse all selected table CSVs before mutating the database
        parsed_tables: dict[str, list[dict]] = {}
        for tbl_name in tables_to_import:
            table_obj = db.metadata.tables[tbl_name]
            headers, raw_rows = _read_csv_rows_from_zip(zf, available_table_files[tbl_name])
            valid_cols = {c.name: c for c in table_obj.columns}
            coerced_rows: list[dict] = []

            for line_num, raw_row in enumerate(raw_rows, start=2):
                coerced: dict = {}
                for col_name in headers:
                    if col_name not in valid_cols:
                        continue
                    col = valid_cols[col_name]
                    raw_val = raw_row.get(col_name, "")
                    try:
                        val = _coerce_value(col, raw_val)
                    except ValueError as exc:
                        raise BackupServiceError(f"Table '{tbl_name}' row {line_num}: {exc}") from exc
                    coerced[col_name] = val
                coerced_rows.append(coerced)
            parsed_tables[tbl_name] = coerced_rows

        # Admin lockout safety validation when replacing core_users
        if clean_mode == "replace" and "core_users" in parsed_tables:
            has_active_admin = any(
                bool(r.get("is_admin")) and (r.get("is_active") is not False)
                for r in parsed_tables["core_users"]
            )
            if not has_active_admin:
                raise BackupServiceError(
                    "Cannot replace 'core_users': the CSV must contain at least one active Administrator account."
                )

        try:
            # Step A: In Replace mode, delete selected tables in reverse topological order
            if clean_mode == "replace" and tables_to_import:
                if "core_users" in tables_to_import:
                    users_tbl = db.metadata.tables["core_users"]
                    null_vals = {c: None for c in USER_DEFERRED_FK_COLS if c in users_tbl.c}
                    if null_vals:
                        db.session.execute(users_tbl.update().values(**null_vals))

                for tbl_name in reversed(tables_to_import):
                    table_obj = db.metadata.tables[tbl_name]
                    res = db.session.execute(table_obj.delete())
                    rows_deleted += int(res.rowcount or 0)

            # Step B: Insert / Upsert rows in forward topological order
            for tbl_name in tables_to_import:
                table_obj = db.metadata.tables[tbl_name]
                spec = TABLE_SPEC_MAP[tbl_name]
                pk_cols = list(table_obj.primary_key.columns)
                pk_names = {c.name for c in pk_cols}

                for line_num, row_data in enumerate(parsed_tables[tbl_name], start=2):
                    working = dict(row_data)

                    # Defer circular FKs on core_users to Phase 2
                    if tbl_name == "core_users":
                        deferred_vals = {}
                        for fk_col in USER_DEFERRED_FK_COLS:
                            if fk_col in working and working[fk_col] is not None:
                                deferred_vals[fk_col] = working[fk_col]
                                working[fk_col] = None
                        if deferred_vals:
                            lookup = (
                                {"id": working["id"]}
                                if working.get("id") is not None
                                else {"username": working.get("username")}
                            )
                            deferred_user_fks.append((lookup, deferred_vals))

                    if clean_mode == "replace":
                        insert_payload = _prepare_insert_payload(table_obj, working)
                        db.session.execute(table_obj.insert().values(**insert_payload))
                        rows_inserted += 1
                    else:
                        existing = _find_existing_row(table_obj, spec, working)
                        if existing is not None:
                            update_payload = _prepare_update_payload(table_obj, working, pk_names)
                            if update_payload:
                                upd_stmt = table_obj.update()
                                for pk_c in pk_cols:
                                    upd_stmt = upd_stmt.where(pk_c == existing[pk_c.name])
                                db.session.execute(upd_stmt.values(**update_payload))
                            rows_updated += 1
                        else:
                            insert_payload = _prepare_insert_payload(table_obj, working)
                            db.session.execute(table_obj.insert().values(**insert_payload))
                            rows_inserted += 1

            # Step C: Phase 2 — Restore deferred circular FKs on core_users (only if targets exist)
            if deferred_user_fks:
                users_tbl = db.metadata.tables["core_users"]
                for lookup, deferred_vals in deferred_user_fks:
                    safe_vals = {}
                    for fk_col_name, fk_val in deferred_vals.items():
                        col_obj = users_tbl.c.get(fk_col_name)
                        if col_obj is None:
                            continue
                        fk_target = next(iter(col_obj.foreign_keys), None)
                        if fk_target is not None:
                            target_tbl = fk_target.column.table
                            exists = db.session.scalar(
                                select(func.count()).select_from(target_tbl).where(fk_target.column == fk_val)
                            )
                            if exists:
                                safe_vals[fk_col_name] = fk_val
                        else:
                            safe_vals[fk_col_name] = fk_val
                    if safe_vals:
                        upd_u = users_tbl.update()
                        if lookup.get("id") is not None:
                            upd_u = upd_u.where(users_tbl.c.id == lookup["id"])
                        elif lookup.get("username"):
                            upd_u = upd_u.where(users_tbl.c.username == lookup["username"])
                        else:
                            continue
                        db.session.execute(upd_u.values(**safe_vals))

            # Step D: Sync PostgreSQL auto-increment sequences
            _sync_postgres_sequences(tables_to_import)

            db.session.commit()
        except BackupServiceError:
            db.session.rollback()
            raise
        except Exception as exc:
            db.session.rollback()
            raise BackupServiceError(f"Database import failed (rolled back): {exc}") from exc

        # Step E: Extract physical file bundles only after DB transaction succeeded
        files_restored = 0
        files_skipped = 0
        if bundles_to_import:
            files_restored, files_skipped = _extract_file_bundles(
                zf, bundles_to_import, overwrite_files=overwrite_files
            )

    discard_staged_backup(token)
    return {
        "mode": clean_mode,
        "tables_processed": len(tables_to_import),
        "rows_inserted": rows_inserted,
        "rows_updated": rows_updated,
        "rows_deleted": rows_deleted,
        "files_restored": files_restored,
        "files_skipped": files_skipped,
    }


def _prepare_insert_payload(table_obj, working: dict) -> dict:
    """Build an INSERT dict that omits empty autoincrement PKs and empty NOT NULL columns with defaults."""
    payload = {}
    for col_name, val in working.items():
        col = table_obj.c[col_name]
        if val is None:
            if col.primary_key and isinstance(col.type, Integer):
                continue  # Let DB auto-assign ID
            if not col.nullable and (col.default is not None or col.server_default is not None):
                continue  # Let SQLAlchemy/DB default kick in
            if not col.nullable and isinstance(col.type, (String, Text)):
                payload[col_name] = ""
                continue
        payload[col_name] = val
    return payload


def _prepare_update_payload(table_obj, working: dict, pk_names: set[str]) -> dict:
    """Build an UPDATE dict excluding PKs and preserving existing NOT NULL values when CSV cell is blank."""
    payload = {}
    for col_name, val in working.items():
        if col_name in pk_names:
            continue
        col = table_obj.c[col_name]
        if val is None and not col.nullable:
            continue  # Do not blank out non-nullable fields during partial CSV merge
        payload[col_name] = val
    return payload
