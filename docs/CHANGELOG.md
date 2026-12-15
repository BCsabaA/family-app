# Changelog

All notable changes to `family-app` are documented in this file.
Versioning follows the project's `X.Y.Z` scheme:
- **X:** New application module added to the suite
- **Y:** New feature or enhancement added
- **Z:** Bug fixes, patches, or minor maintenance

## [10.7.1] - 2026-12-14
### Fixed & Improved
- **Mobile Taskbar Fit:** Hid the active app label on extra-small screens (`d-none d-sm-inline`, icon + caret only) and weather city name below medium screens (`d-none d-md-inline`), preventing the weather and date/clock buttons from clipping on mobile viewports.
- **Documents Storage Diagnostics:** Added fallback resolution to `instance/documents`, server warning logging on missing physical files, and a `Missing on disk` badge on the Document detail page.

## [10.7.0] - 2026-12-14
### Added
- **Finance Analytics & Charts (`/finance/analytics`):** Added a dedicated interactive Chart.js 4 analytics dashboard (linked in the Family Finance taskbar submenu and header) with currency filtering and full dark/light theme support.
- **6 Interactive Financial Charts (AJAX Stepper APIs):**
  1. *Monthly Budget vs. Actual by Category* (`◀ Month ▶` stepper, Active Only / All Categories toggle, vertical/horizontal switch, over-budget & uncategorized highlighting, monthly KPIs).
  2. *Monthly Spending Breakdown* doughnut chart with category colors and total spent center label.
  3. *Annual Monthly Overview* (`◀ Year ▶` stepper: 12-month Income vs. Planned vs. Actual grouped bars + toggleable Net Cash-Flow line and savings rate KPI).
  4. *Cumulative Savings / Cash-Flow (YTD)* area chart.
  5. *Top 10 Payees / Merchants* horizontal bar chart switchable between selected month and selected year.
  6. *Category Annual Trend* 12-month Planned vs. Actual chart with dashed active-month average line.

## [10.6.1] - 2026-12-14
### Improved
- **Master Data Payees Filter & Modal UX:** Added `— None (Uncategorized) —` filtering on `default_category_id` in `/master-data/payees` and upgraded the Default Finance Category input in the Add/Edit Payee modals to `render_searchable_select` (with inline `+` quick-create).

## [10.6.0] - 2026-12-08
### Added
- **Cross-Source Bank Reconciliation (`POSSIBLE_MATCH`):** Bank import dry-run preview now detects unreconciled manual, shopping-checkout, and online-order transactions in the target wallet matching exact amount within a configurable `±match_window_days` window (default `±4` days, saved per profile), allowing per-row selection to **Link & Keep Splits** (preserving existing category splits/attachments), **Import as New**, or **Skip**.
- **Learned Bank Payee Aliases (`fin_payee_aliases`):** Automatically maps raw bank merchant strings (e.g. `LIDL 1042 BUDAPEST`) to canonical payees on future imports (inheriting default categories without creating duplicate pending payees). Aliases are learned automatically when linking reconciled bank rows or merging payees in Inbox/Master Data, and can be manually added or removed in `/admin/bank-imports`.
- **Safe Batch Rollback & Backup Integration:** Rolling back a bank import batch deletes only transactions created by that batch (`import_batch_id`), while safely preserving and unlinking any reconciled manual/checkout transactions (`reconciled_batch_id`); registered `fin_payee_aliases` in `backup_service.py` and added idempotent schema upgrades in `app/cli.py`.
- **1-Based Header Row Selection & Header Reload:** Upload form now supports specifying the exact 1-based physical header row number (e.g. row `16` for OTP exports, preserving blank metadata rows) plus optional saved-profile preselection and a 1-click **Reload Headers** button in Step 2.
- **Inline Payee & Category Editing in Import Preview:** Step 3 preview now provides reusable searchable selects (`+` quick-create enabled) for both Payee and Category on every new row, with automatic Payee -> default Category fill, live propagation across identical raw bank strings, and automatic `PayeeAlias` learning on import.

## [10.5.0] - 2026-12-07
### Added
- **Generalized Bank Statement Import Engine (`CSV` / `XLSX`):** Added `/admin/bank-imports` (linked in the Admin taskbar submenu, Admin dashboard, and Backup Manager) with `openpyxl` Excel support, auto-detected CSV delimiter/encoding (`UTF-8` / `Windows-1250`), header-row skipping, flexible signed vs. Debit/Credit column mapping, reusable saved profiles (`fin_bank_import_profiles`, e.g. OTP, Revolut), dry-run previews, and automatic duplicate detection via external reference or deterministic row fingerprints.
- **Import Batch History & 1-Click Rollback (`fin_bank_import_batches`):** Saves named period batches (auto-suggested from profile + statement date range) with imported/duplicate/new master-data metrics and 1-click rollback to delete all transactions from a mistyped batch.
- **Pending Master Data Review & Merge:** Unknown bank-imported Payees and Finance Categories are created with `is_pending_review=True` and surfaced in both Master Data (`Pending Review Only` filter) and Evening Review / Inbox with 1-click **Approve** or **Merge into existing** (reassigning transactions cleanly).

## [10.4.0] - 2026-12-06
### Added
- **Online Orders & Package Tracking (`shop_online_orders`):** Added dedicated `/shopping/orders` dashboard (linked in the Shopping taskbar submenu and Shopping Lists header) with multi-item bundling directly from Shopping Lists (`ORDERED` item status), vendor & carrier (`CARRIER` Payee type) linking, order/tracking numbers, clickable tracking URLs, parcel locker pickup PIN codes, delivery/payment types (`COURIER`, `PARCEL_LOCKER`, `PICKUP_POINT`, `STORE_PICKUP`, `POST`, `PREPAID`, `COD`), and 1-click status progression.
- **1-Click Putaway & Finance Integration:** Delivering an online order receives stocked items into Inventory bins and optionally logs a categorized Finance expense including a dedicated shipping-cost split line.
- **Calendar, Inbox & Backup Integration:** Added expected deliveries and pickup deadlines to Family Calendar (`orders` layer) and Evening Review / Inbox urgent package alerts; added `shop_online_orders` to `backup_service.py` in topological dependency order and added `online_order_id` schema upgrade in `app/cli.py`.

## [10.3.0] - 2026-12-05
### Added
- **Multi-Unit of Measure (UoM) Conversions (`inv_item_units`):** Catalog items now support alternative packaging units with conversion multipliers to their base unit (e.g. `1 pack = 6 pcs`), default receive/count unit selection, and automatic packaging breakdowns on Stock and Stocktake views.
- **Multi-Barcode Catalog (`inv_item_barcodes`) & Lookup API:** Generic catalog items can hold multiple manufacturer and packaging barcodes tied to specific units, with primary barcode designation, barcode search on the Stock Dashboard, and `GET /inventory/api/barcode-lookup` auto-selection in Receive Stock and Bin Stocktake.
- **Opened Batch Tracking & Open/Move Workflow:** Added `is_opened` and `opened_at` to `inv_batches`, sealed/opened filtering, an `OPEN` audit log movement type, and a per-batch Open modal supporting partial-quantity opening, unit selection, optional bin relocation (e.g. Pantry -> Fridge), and shorter post-opening expiration dates.
- **Bin Stocktake v2 & Backup Integration:** Extended Bin Stocktake (`inv_stocktake_lines.is_opened`) to count using alternative units with live base-unit conversion preview, barcode lookup, and separate Sealed vs. Opened reconciliation; registered `inv_item_units` and `inv_item_barcodes` in `backup_service.py`.

## [10.2.0] - 2026-12-05
### Added & Improved
- **Finalized Single-Line Finance Quick Entry:** Transactions recorded via the `/finance/transactions` Quick Entry bar now save directly as finalized (non-pending) entries with an optional note field, while Desktop Quick Command Center captures continue respecting `quick_transaction_pending`.
- **Complete Monthly Budget Matrix:** Monthly Budget now displays all active expense and saving categories (including unplanned categories at `0.00`), highlights unplanned spending with an `Unplanned` badge, includes a quick `Show all categories` / `Planned / Active only` filter toggle, and supports 1-click inline planned-budget editing per row.
- **6 New Themes & Full Light Mode Polish:** Added 3 dark themes (`Crimson Velvet`, `Rose Noir`, `Warm Espresso`) and 3 light themes (`Nordic Frost`, `Blossom Pink`, `Cherry Cream`), unified light-mode contrast styling across glass panels, taskbar, inputs, and dropdowns, and upgraded the Theme Settings modal to visual color-swatch cards.

## [10.1.0] - 2026-12-01
### Added & Improved
- **Smart Payee -> Category Auto-Sync:** Selecting or changing a Payee now automatically populates its default Finance Category across Desktop Quick Expense, Finance Quick Entry, Detailed/Edit Transaction modals, Recurring templates, and Evening Review / Inbox (with backend fallback in `quick_add_transaction`).
- **Finance Quick Entry & Smart Splits:** Added a Date Picker and searchable Category selector to the Finance Quick Entry bar, converted split category rows and Recurring Payee/Category inputs to `render_searchable_select`, added live remaining-amount badges (`Remaining to allocate` / `Fully allocated` / `Over total`), and automated remaining-amount prefill on split rows.
- **Session Watchdog & Silent CSRF Refresh:** Added `GET /session-status`, silent background CSRF token refresh on active sessions, a persistent top refresh warning banner when sessions expire, a graceful `CSRFError` handler, and configurable `WTF_CSRF_TIME_LIMIT` (default 4h).
- **User Settings & Taskbar:** Added self-service Password Change card and a `show_desktop_apps` Desktop shortcuts visibility toggle (`core_users` + idempotent schema upgrade) to `/settings`; updated the taskbar clock to display date, weekday abbreviation, and time (responsive full/compact formats in EN/HU).

## [10.0.1] - 2026-11-29
### Fixed
- Fixed fresh PostgreSQL bootstrap `ForeignKeyViolation` in `flask admin init-db` by seeding currencies and countries before creating the initial admin user (`app/cli.py`).
- Parameterized `docker-compose.yml` container names with `COMPOSE_PROJECT_NAME` so dev and prod stacks can coexist safely on the same host.

## [10.0.0] - 2026-11-28
### First Public Release (Pre-Release / Beta)
- **Production Hardening:** Enforced mandatory non-default `SECRET_KEY` in `ProductionConfig`, fixed `MAX_CONTENT_LENGTH` indentation (256 MB default for full Backup ZIP imports), added `TRUST_PROXY` (`ProxyFix`) and `SESSION_COOKIE_SECURE` support, fixed `/health` environment reporting (`APP_ENV`), and raised Gunicorn timeout to `120s`.
- **Standalone Docker Stack & CI:** Standardized `docker-compose.yml` for standalone PostgreSQL 16 with healthchecks and all persistent volumes (`pgdata`, `notes`, `attachments`, `documents`); updated `.github/workflows/ci.yml` with `pybabel compile` step and `.env.example` / `.gitignore`.
- **Test Isolation:** Updated `tests/conftest.py` to route all file storage directories (`notes`, `attachments`, `documents`) to temporary directories during `pytest` runs, and added `tests/test_v1000_release_hardening.py`.
- **Documentation & Cleanup:** Rewrote `README.md`, `docs/ARCHITECTURE.md`, `docs/SETUP.md`, and `docs/SPECIFICATION.md` for the complete v10.0.0 feature set; removed one-off migration script and duplicate root `SPECIFICATION.md`.

## [9.9.0] - 2026-11-28
### Added
- Added **Backup & Restore Manager** admin subpage (`/admin/backups`, linked in the Admin taskbar submenu and Admin dashboard) powered by `app/services/backup_service.py` with full English (`en`) and Hungarian (`hu`) localization.
- Added selective **ZIP Export** producing semicolon-delimited UTF-8 BOM CSVs in canonical topological dependency order (`tables/01_...csv`), `manifest.json`, quick presets (Full Backup, Database Only, Master Data Only, Add Dependencies), empty CSV templates mode (headers only), and 3 selectable file bundles (`attachments`, `documents`, `notes`).
- Added 2-step **Dry-Run Inspection & Transactional Import** supporting both **Merge / Upsert** (bulk CSV loading, manual ZIPs without `manifest.json`) and **Replace / Restore** (exact snapshot restore with 2-phase circular `core_users` FK handling, admin lockout protection, Zip-Slip traversal defense, and PostgreSQL sequence synchronization).
- Added `flask admin backup-export` CLI command for automated server backups (`app/cli.py`).
- Added comprehensive integration test suite (`tests/test_v990_backup_restore.py`).

## [9.8.8] - 2026-11-27
### Added & Fixed
- Completed full English (`en`) and Hungarian (`hu`) Flask-Babel localization across all 15 Master Data Hub sub-pages (`app/templates/master_data/*.html`) and every flash message in `app/blueprints/master_data/routes.py`.
- Removed remaining hardcoded Hungarian placeholders/labels in Master Data sub-pages (`items.html`, `document_types.html`, `projects.html`, `stores.html`, `tags.html`) and fixed the garbled Croatia flag emoji placeholder in `countries.html`.
- Fixed Jinja2 `DeprecationWarning` on backslash escaping in `app/templates/admin/index.html`.
- Added full 15-subpage bilingual integration test suite (`tests/test_v988_i18n_master_data_subpages.py`).

## [9.8.7] - 2026-11-27
### Added & Fixed
- Localized Admin & Settings (`admin/index.html`, `app/blueprints/admin/routes.py`), Documentation Hub (`docs/index.html`, `app/blueprints/docs/routes.py`), and the Master Data Hub overview (`master_data/index.html`) for English (`en`) and Hungarian (`hu`).
- Fixed `docs/index.html` sidebar variable lookup (`available_docs or documents`) and closed the `.container` wrapper before top-level modals in `master_data/index.html`.
- Added bilingual Admin, Docs & Master Data Hub integration test suite (`tests/test_v987_i18n_admin_docs_master_hub.py`).

## [9.8.6] - 2026-11-27
### Added & Fixed
- Localized Documents Vault (`documents/index.html`, `documents/detail.html`, `app/blueprints/documents/routes.py`) and Family Calendar (`calendar/index.html`, `app/blueprints/calendar/routes.py`, `app/services/calendar_service.py`) for English (`en`) and Hungarian (`hu`).
- Added locale-aware month headers (`format_month_label`), weekday headers, unified 6-layer calendar entry labels, and bilingual reminder/preparation task defaults.
- Removed leftover duplicate `resolve_inline_tags(...)` calls in `app/blueprints/documents/routes.py` that would raise a `NameError` when adding inline tags on Documents.
- Updated `tests/test_v940_calendar.py` for default English calendar labels and added bilingual Documents & Calendar test suite (`tests/test_v986_i18n_documents_calendar.py`).
## [9.8.5] - 2026-11-27
### Added & Fixed
- Localized the Projects & Tasks module (`tasks/index.html`, `tasks/list.html`, `tasks/board.html`, `app/blueprints/tasks/routes.py`) and Family Notes module (`notes/index.html`, `notes/_editor_modal.html`, `app/blueprints/notes/routes.py`) for English (`en`) and Hungarian (`hu`).
- Fixed the checklist auto-reopen modal ID lookup in `tasks/list.html`, fixed Searchable Select project syncing on note open/edit in `notes/_editor_modal.html`, cleaned up garbled emoji characters in Task dropdowns, and made note delete confirmations quote-safe via `data-confirm`.
- Added bilingual Tasks & Notes integration test suite (`tests/test_v985_i18n_tasks_notes.py`).

## [9.8.4] - 2026-11-26
### Added & Fixed
- Localized the Family Finance module (`finance/index.html`, `finance/transactions.html`, `app/blueprints/finance/routes.py`) and attachment route flashes (`app/blueprints/attachments/routes.py`) for English (`en`) and Hungarian (`hu`).
- Cleaned up mixed Hungarian parentheticals in Finance dropdowns and modals into pure English source strings with full Hungarian translations.
- Fixed Edit Recurring Template modals in `finance/index.html` being placed outside `{% endblock %}`, fixed the `btn-sm.btn-success` class typo on the wallet edit save button, added the missing `Actions` column header to the recurring templates table, and passed default `today` date to `transactions.html`.
- Added bilingual Finance integration test suite (`tests/test_v984_i18n_finance.py`).

## [9.8.3] - 2026-11-26
### Added & Improved
- Localized the entire Shopping & Prices module (`shopping/lists.html`, `shopping/stores.html`, `shopping/catalog.html`, `app/blueprints/shopping/routes.py`) for English (`en`) and Hungarian (`hu`).
- Cleaned up stray Hungarian parentheticals in the Checkout modal and Catalog form, fixed garbled emoji characters, fixed a stray double-quote in `lists.html`, and fixed `min_quantity` prefill in the Catalog edit modal.
- Added bilingual Shopping integration test suite (`tests/test_v983_i18n_shopping.py`).

## [9.8.2] - 2026-11-26
### Added & Improved
- Localized the entire Home Inventory module (`inventory/index.html`, `inventory/stock.html`, `inventory/stocktake.html`, `inventory/history.html`, `app/blueprints/inventory/routes.py`) and the shared attachment/lightbox component (`components/_attachment_modal.html`) for English (`en`) and Hungarian (`hu`).
- Cleaned up residual mixed Hungarian/English labels (such as `(Leltár)` and `(Lejárati idő kezelt cikk)`) into pure English source strings with full Hungarian translations, and fixed garbled emoji characters in Inventory dropdowns.
- Added bilingual Inventory integration test suite (`tests/test_v982_i18n_inventory.py`).

## [9.8.1] - 2026-11-26
### Added & Improved
- Localized Desktop (`app/templates/desktop/index.html`), Quick Command Center, Evening Review / Inbox (`app/templates/desktop/inbox.html`), desktop routes/flashes (`app/blueprints/desktop/routes.py`), and the reusable Searchable Select component (`app/templates/components/_searchable_select.html`) for English (`en`) and Hungarian (`hu`).
- Standardized the Desktop Finance Pulse widget from hardcoded Hungarian strings to clean English source strings (`Liquid Cash Balance`, `Monthly Budget`) with full Hungarian translations.
- Fixed container nesting and section ordering (Sections 1–7) in `app/templates/desktop/inbox.html`.
- Added bilingual Desktop & Inbox integration test suite (`tests/test_v981_i18n_desktop_inbox.py`).

## [9.8.0] - 2026-11-26
### Added
- Integrated `Flask-Babel` (`en` default + `hu` optional) with per-user `language` preference (`core_users.language`), idempotent schema upgrade in `app/cli.py`, `babel.cfg`, compiled Hungarian catalog (`app/translations/hu/LC_MESSAGES/messages.po`), and automatic `pybabel compile` in `Dockerfile`.
- Added **Interface Language** selector to User Preferences (`/settings`) and localized the global taskbar, Start Menu, submenus, global modals, Login page, and Settings page.
- Standardized the Family Weather service & 30-day modal (`app/services/weather_service.py`, `app/templates/components/_weather_modal.html`) to clean English source strings with on-read localization so a single `WeatherCache` entry serves both English and Hungarian users seamlessly.
- Added integration test suite (`tests/test_v980_i18n_babel.py`).

## [9.7.1] - 2026-11-25
### Added
- Extended the Family Weather statistical horizon from 14 to 16 days for a full **30-day** forecast (`14` numerical + `16` 5-year climatology days) in `app/services/weather_service.py`.
- Added an interactive **30-Day Monthly Overview Chart** directly below the daily hourly chart in `app/templates/components/_weather_modal.html` plotting daily Max/Min °C, Precipitation bars (mm), and Max Wind (km/h), with dashed segments for statistical days, weekend-highlighted X-axis labels, and click-to-select day syncing.
- Added integration test (`tests/test_v971_weather_monthly_chart.py`).

## [9.7.0] - 2026-11-25
### Added
- Added Family Weather Forecast module (`app/models/weather.py`, `app/services/weather_service.py`, `app/blueprints/weather/`, `app/templates/components/_weather_modal.html`) powered by Open-Meteo (API-key-free) with persistent DB caching (`weather_cache`) and per-user city search history (`weather_search_history`).
- Added live asynchronous **Taskbar Weather Button** directly left of the taskbar clock displaying current WMO weather icon, temperature (°C), and the user's home city.
- Added **4-Week (28-Day) Weather Modal** featuring live city search with 2-click history dropdown, 1-click home city switch, 14-day numerical forecast + 14-day 5-year historical climatology average, weekend highlighting, and an interactive multi-axis hourly Chart.js graph (Temperature °C, Precipitation mm, Wind km/h).
- Added **Weather Home City** preference (`weather_city`, `weather_lat`, `weather_lon`) in User Preferences (`/settings`) with live city autocomplete and idempotent schema upgrades in `app/cli.py`.
- Added offline mocked integration test suite (`tests/test_v970_weather.py`).

## [9.6.1] - 2026-11-24
### Added
- Added **Inventory Category** filter (including `Uncategorized`) to the Stock Dashboard filter bar (`app/blueprints/inventory/routes.py`, `app/templates/inventory/stock.html`).
- Made the **Low Stock Alerts** panel on Stock Dashboard collapsible and collapsed by default, with a filter-style pill toggle button showing the count of low-stock items (`app/templates/inventory/stock.html`).
- Added integration test suite (`tests/test_v961_stock_category_filter_and_collapsible_alerts.py`).

## [9.6.0] - 2026-11-23
### Added
- Added `track_expiration` flag on `InventoryItem` across Inventory Master Data, Unified Catalog, and Master Data Hub, plus admin-configurable global `EXPIRY_ALERT_DAYS` (`SystemSetting` & `/admin`).
- Added multi-row expiry splitting to `Receive Stock`, plus per-batch `Edit Batch` (with auto-merge) and `Split Batch` workflows and expiry filtering (`expired`, `expiring_soon`, `missing_expiry`, `valid`) on Stock Dashboard (`/inventory/stock`).
- Upgraded Bin Stocktake (`/inventory/stocktake`) to count and reconcile stock by `(item_id, expiration_date)` pairs.
- Added Section 6 (**Stock Missing Expiration Date** with inline Set & Split) and Section 7 (**Expired Stock Batches** with Scrap & Date Update) to Evening Review (`/inbox`).
- Added integration test suite (`tests/test_v960_batch_expiry_and_stocktake.py`).

## [9.5.2] - 2026-11-23
### Fixed
- Added `is_reviewed` flag to `TaskItem` (`app/models/task.py`, `app/cli.py`) so Inbox tasks (such as project-less document renewal reminders) are properly dismissed from Evening Review (`/inbox`) when approved, even without assigning a project (`app/blueprints/desktop/routes.py`).
- Added integration test (`tests/test_v952_inbox_task_review.py`).

## [9.5.1] - 2026-11-22
### Added
- Added `Payee` Searchable Select (`+`) picker to the Finance Transactions Quick Entry bar and `Date From` / `Date To` range filters to the Transactions filter panel (`app/templates/finance/transactions.html`, `app/blueprints/finance/routes.py`).
- Updated Family Calendar 30-day Agenda view to display all days including empty days (compact date + weekday + `+ Add` button) for faster mobile/tablet event capture (`app/blueprints/calendar/routes.py`, `app/templates/calendar/index.html`).
- Added integration test suite (`tests/test_v951_fixes_and_agenda.py`).

### Fixed
- Fixed empty Assignee dropdown in Evening Review (`/inbox`) Inbox Tasks section by listing all users without the broken `is_active` filter (`app/blueprints/desktop/routes.py`).

## [9.5.0] - 2026-11-22
### Added
- Added `WEEKLY`, `MONTHLY`, and `YEARLY` recurrence expansion to Family Calendar (`app/services/calendar_service.py`) with automatic anniversary/age counter (e.g., `(4.)`) on yearly events.
- Added built-in Hungarian public holidays layer (`holidays`, including fixed and movable Easter/Pentecost dates).
- Added **Next 7 Days — Family Calendar** mini-widget to the Desktop dashboard (`app/blueprints/desktop/routes.py`, `app/templates/desktop/index.html`).
- Added RFC 5545 `.ics` (iCalendar) export endpoints for both single events (`/calendar/<id>/export.ics`) and the full calendar (`/calendar/export.ics`).
- Added integration test suite (`tests/test_v950_calendar_recurrence_holidays_ics.py`).

## [9.4.0] - 2026-11-22
### Added
- Added Family Calendar (Naptár) module (`CalendarCategory` and `CalendarEvent` models, `calendar_service.py`, `/calendar` blueprint, Monthly Grid & 30-day Agenda views).
- Added 5 toggleable unified timeline layers: Family Events, Task Deadlines, Document Expiries, Recurring Finance Bills, and Inventory Stock Expiries.
- Added 1-click preparation Task creation from calendar events (`POST /calendar/<id>/create-task`).
- Added `Calendar Categories` management (`/master-data/calendar-categories`) to Master Data Hub and `calendar_category` inline quick-create (`+`).
- Made the taskbar clock a direct link to `/calendar/` (`app/templates/base.html`) and added `week_start_day` preference (`Monday` / `Sunday` / `Saturday`) in User Preferences (`/settings`).
- Added integration test suite (`tests/test_v940_calendar.py`).

## [9.3.0] - 2026-11-19
### Added
- Added Document Types management (`/master-data/document-types`) to the Master Data Hub (`app/blueprints/master_data/routes.py`, `app/templates/master_data/document_types.html`, `app/templates/master_data/index.html`, and taskbar submenu).
- Upgraded Family Member (`owner_id`) selector on Document creation and edit modals to `Searchable Select (+)` with inline `family_member` creation (supports managing documents for non-login family members such as children).
- Added integration test suite (`tests/test_v930_doc_types_and_family_members.py`).

## [9.2.0] - 2026-11-19
### Added
- Added 1-click Reminder / Renewal Task generator (`POST /documents/<id>/reminders/add`) linking `TaskItem` (`document_id`) to `DocumentRecord`, pre-filling due date, project, tags, and optional recurrence.
- Added Document Renewal workflow (`POST /documents/<id>/renew`) that archives the previous version and creates a new `ACTIVE` document inheriting metadata.
- Added Section 5 (**Expiring & Expired Documents**) to the Evening Review & Inbox workspace (`/inbox`).
- Added idempotent `task_items.document_id` schema upgrade in `app/cli.py` and integration test suite (`tests/test_v920_documents_reminders_and_renewal.py`).

## [9.1.0] - 2026-11-19
### Added
- Added Documents Vault (Iratok) module (`DocumentType`, `DocumentRecord`, `DocumentFile` models in `app/models/document.py`, service layer in `app/services/document_service.py`, `/documents` blueprint, and templates).
- Implemented two-group file storage in a flat timestamped directory (`/app/data/documents`): viewable & taggable Official Scans (`SCAN`: PDF/images) and download-only Helper Attachments (`ATTACHMENT`: forms, letters, spreadsheets).
- Added one-click ZIP archive download (`/documents/<id>/download-zip`), official document number quick-copy button, KPI expiry alerts, collapsible filter bar, and `doc_type` Searchable Select (`+`) support.
- Added persistent `family_documents_data` Docker volume and integration test suite (`tests/test_v910_documents.py`).

## [9.0.0] - 2026-11-18
### Added
- Moved the Checklist "Add step" input bar to the top of Checklist modals across Kanban Board and Task Workspace, and restricted automatic input focus (`focus_checklist=1`) strictly to adding a new item (toggling or deleting a step no longer triggers keyboard focus).
- Added `— None (Uncategorized) —` (`category_id=none`) filtering for Catalog Items in Master Data (`/master-data/items`) and Unified Catalog (`/shopping/catalog`).
- Added Section 4 (**Uncategorized Active Catalog Items**) to the Evening Review & Inbox workspace (`/inbox`) with inline `Searchable Select (+)` categorization (`POST /inbox/items/<id>/categorize`).
- Added universal collapsible Filter Panels (`Filters (active / total)`) across all filterable pages (`app/templates/base.html`).
- Added integration test suite (`tests/test_v900_release.py`).

## [8.6.0] - 2026-11-18
### Added
- Added Inventory Bin Stocktake (Leltár) module (`InventoryStocktake` and `InventoryStocktakeLine` models in `app/models/inventory.py`, reconciliation logic in `app/services/inventory_service.py`, `/inventory/stocktake` routes in `app/blueprints/inventory/routes.py`, and `app/templates/inventory/stocktake.html`).
- Supported selecting a Storage Location + Bin, recording physical counts via `Searchable Select (+)` (in exact `=` or cumulative `+` mode), previewing book vs. counted variance (`Δ`), and reconciling bin stock on completion via automatic surplus (`+`) and shortage (`-`) `ADJUST` transactions.
- Added integration test suite (`tests/test_v860_inventory_stocktake.py`).

## [8.5.1] - 2026-11-18
### Fixed
- Pre-created persistent volume directories (`/app/data/notes`, `/app/data/attachments`, `/app/instance/attachments`) with `appuser:appuser` ownership in `Dockerfile` to prevent `PermissionError` on Docker volume mounts.
- Added writable `instance/attachments` fallback handling in `get_attachments_storage_dir()` (`app/services/attachment_service.py`) to guard against read-only or root-owned mount paths.

## [8.5.0] - 2026-11-17
### Added
- Added direct Product Photo upload (`photo` file input) to Catalog Item creation and edit modals across Unified Catalog (`app/templates/shopping/catalog.html`, `app/blueprints/shopping/routes.py`) and Master Data Hub (`app/templates/master_data/items.html`, `app/blueprints/master_data/routes.py`).
- Added clickable product photo thumbnails (`render_item_thumbnail`) and a full-size image lightbox modal (`render_item_image_lightbox_modal` in `app/templates/components/_attachment_modal.html`) on In-Store Shopping Lists (`/shopping/lists`), Unified Catalog (`/shopping/catalog`), and Master Data Items (`/master-data/items`).
- Added integration test suite (`tests/test_v850_item_photos_and_thumbnails.py`).

## [8.4.0] - 2026-11-17
### Added
- Completed system-wide rollout of the reusable `Searchable Select (+)` component across remaining model-reference dropdowns:
  - Finance Transactions (`app/templates/finance/transactions.html`): Quick Entry wallet, Detailed & Edit Transaction source/target wallets and payee pickers.
  - Shopping Lists & Unified Catalog (`app/templates/shopping/lists.html`, `app/templates/shopping/catalog.html`): New/Edit List default store, Edit Line preferred store, Checkout fallback bin & wallet, and Catalog Item category/unit/default bin pickers.
  - Inventory Stock (`app/templates/inventory/stock.html`): Per-batch Transfer target bin picker.
  - Kanban Board (`app/templates/tasks/board.html`): Add & Edit Task project pickers.
  - User Preferences (`app/templates/auth/settings.html`): All 6 default entity selectors.
- Added integration test suite (`tests/test_v840_full_searchable_select_rollout.py`).

## [8.3.0] - 2026-11-17
### Added
- Added `default_country_code` and `default_currency_code` preferences to `User` (`app/models/user.py`, `app/templates/auth/settings.html`) pre-filling Store and Wallet creation forms.
- Replaced the single-category Store Aisle modal with an interactive alphabetical Checkbox Aisle Sequence Wizard (`app/templates/shopping/stores.html`, `replace_store_aisles` in `app/services/shopping_service.py`) featuring live `#1..#N` sequence numbering, automatic renumbering on uncheck, and one-click Copy Aisle Order from another store.
- Added one-time reset of legacy store aisle mappings in `ensure_schema_upgrades()` (`app/cli.py`).
- Added integration test suite (`tests/test_v830_aisle_wizard_and_geo_defaults.py`).

### Fixed
- Fixed Searchable Select dropdown menus clipping behind adjacent cards/rows by dynamically elevating ancestor container stacking contexts (`searchable-select-elevated` in `app/templates/components/_searchable_select.html`).

## [8.2.0] - 2026-11-17
### Added
- Added `Payee` and `Finance Category` Searchable Select (`+`) pickers to the Desktop Quick Expense card pre-filled with the user's `default_payee` and `default_category` (`app/templates/desktop/index.html`, `app/blueprints/desktop/routes.py`).
- Swapped Quick Shopping Item (renamed from Quick Shopping) and Quick Expense card positions on the Desktop Quick Command Center.
- Updated Task Checklist modal ordering across Kanban Board and Task Workspace so incomplete items appear first (alphabetically) followed by completed items (alphabetically).
- Added integration test suite (`tests/test_v820_polish_and_defaults.py`).

### Fixed
- Fixed mobile Start menu column wrapping by switching to a `flex-nowrap` layout (`app/templates/base.html`).
- Removed duplicate Checklist and Edit buttons on Kanban Board cards (`app/templates/tasks/board.html`).
- Updated Markdown Note Editor toolbar buttons to insert only formatting syntax without placeholder template text (`app/templates/notes/_editor_modal.html`).

## [8.1.0] - 2026-11-17
### Added
- Upgraded Desktop Quick Shopping item input to the unified `Searchable Select (+)` catalog picker (`qcc_shopping_item`) with inline item creation and quantity input (`app/templates/desktop/index.html`, `app/blueprints/desktop/routes.py`).
- Replaced legacy item and store/bin selectors with `Searchable Select (+)` in the Shopping List Add Item modal (`app/templates/shopping/lists.html`) and Inventory Receive Stock modal (`app/templates/inventory/stock.html`).
- Enhanced `render_searchable_select` macro with optional `input_name` and `required` attributes (`app/templates/components/_searchable_select.html`).
- Added integration test suite (`tests/test_v810_item_searchable_select.py`).

## [8.0.0] - 2026-11-17
### Added
- Completed full Searchable Select inline `+` quick-creation support across inventory entities (`unit`, `location`, `bin`, `item`) in `POST /master-data/quick-create`.
- Integrated Searchable Select project picker and per-card File Attachment management into the Kanban Board (`app/templates/tasks/board.html`).
- Added persistent `family_attachments_data` Docker volume (`/app/data/attachments`) in `docker-compose.yml`.
- Updated system documentation (`docs/index.md`) and test suite (`tests/test_v800_release.py`) for the v8.0.0 Major Release.
## [7.8.0] - 2026-11-17
### Added
- Added centralized File Attachment subsystem (`Attachment` model in `app/models/attachment.py`, `app/services/attachment_service.py`, and `/attachments` blueprint in `app/blueprints/attachments/`).
- Added reusable attachment badge and management modal (`app/templates/components/_attachment_modal.html`) supporting upload, inline preview/view, download, rename, and deletion for Finance Transactions (`/finance/transactions`) and Catalog Items (`/master-data/items`).
- Added integration test suite (`tests/test_v780_attachments.py`).

## [7.7.0] - 2026-11-16
### Added
- Added Evening Review & Pending Inbox workspace (`/inbox`) in `app/blueprints/desktop/routes.py` and `app/templates/desktop/inbox.html` to review, categorize, and approve pending quick expenses, assign Inbox tasks to projects, and organize unassigned Markdown notes.
- Added live pending review counter badge to the Desktop Quick Command Center and Start menu shortcut.
- Expanded the reusable Searchable Select inline `+` quick-creation API (`POST /master-data/quick-create`) to support `finance_category`, `inventory_category`, `store`, `payee`, and `tag` entities.
- Added integration test suite (`tests/test_v770_inbox_review_and_searchable_select_p2.py`).

## [7.6.0] - 2026-11-16
### Added
- Set Kanban Board (`/tasks/board`) as the default launcher target for the Task Manager application (`app/cli.py`).
- Made Overdue and Due Today task badges clickable across the Kanban Board and Task Workspace to immediately open the task edit modal (`app/templates/tasks/board.html`, `app/templates/tasks/list.html`).
- Added Edit buttons to Kanban Board cards and preserved originating page & filter state (`next`) when saving task edits.
- Created reusable Searchable Select component (`app/templates/components/_searchable_select.html`) with live 'contains' filtering and inline `+` quick-creation (`POST /master-data/quick-create`), deployed on the Desktop Quick Command Center cards (`app/templates/desktop/index.html`).
- Added integration test suite (`tests/test_v760_kanban_and_searchable_select.py`).

## [7.5.1] - 2026-11-16
### Fixed
- Fixed endpoint names in `inject_taskbar_apps()` context processor (`inventory.stock_dashboard`, `inventory.transaction_history`, `tasks.kanban_board`, `tasks.task_list`, `shopping.catalog`) resolving `BuildError` across template renders (`app/__init__.py`).
- Removed legacy top subpage navigation boxes (`app/templates/*/_nav.html`) in favor of the taskbar active-app dropup menu.

## [7.5.0] - 2026-11-16
### Added
- Streamlined desktop workspace by removing top header cards from `desktop/index.html` and integrating version badge (`v7.5.0`), Theme Settings, and Bookmark Management directly into the taskbar Start menu (`app/templates/base.html`).
- Upgraded fullscreen Markdown Note editor `Ctrl+S` / Save action to perform background AJAX saves without closing the modal (`app/templates/notes/_editor_modal.html`).
- Added integration test suite (`tests/test_v750_polish.py`).

## [7.4.0] - 2026-11-15
### Added
- Completed the Centralized Master Data Hub (`/master-data`) with dedicated management pages for Projects (`/master-data/projects`) and Global Tags (`/master-data/tags`).
- Added multi-parameter filtering (lifecycle status, owner, due date range, global tag, active status, `created_by`, and `created_at` date range), modal editing, and safe lifecycle deactivation across Projects and Global Tags.
- Wired automatic `created_by_id` attribution into `task_service.py` for inline tag and project creation.
- Added integration test suite (`tests/test_master_data_projects_tags.py`).

## [7.3.0] - 2026-11-15
### Added
- Added centralized Master Data management pages for Stores (`/master-data/stores`), Countries (`/master-data/countries`), and Currencies (`/master-data/currencies`).
- Added multi-parameter filtering (country, currency, global tag, status, `created_by`, `created_at` date range), modal editing, automatic Store-to-Payee synchronization, and safe deactivation across all Shopping & Geo master data entities.
- Added integration test suite (`tests/test_master_data_shopping_geo.py`).
## [7.2.0] - 2026-11-15
### Added
- Added centralized Master Data management pages for Catalog Items (`/master-data/items`), Inventory Categories (`/master-data/inventory-categories`), Storage Locations (`/master-data/locations`), Storage Bins (`/master-data/bins`), and Units of Measure (`/master-data/units`).
- Added multi-parameter and audit (`created_by`, `created_at` date range) filtering, modal editing, and safe activation/deactivation toggles across all 5 inventory master data entities.
- Added integration test suite (`tests/test_master_data_inventory.py`).

## [7.1.0] - 2026-11-15
### Added
- Standardized lifecycle (`is_active`) and audit metadata (`created_at`, `created_by_id`) across all 12 master data models (`app/models/finance.py`, `app/models/inventory.py`, `app/models/shopping.py`, `app/models/task.py`, `app/models/tag.py`) with automatic non-destructive schema upgrades in `app/cli.py`.
- Added 'Master Data' navigation link to the global Start menu below 'My Preferences' (`app/templates/base.html`).
- Added centralized Master Data Hub (`/master-data`) and full list/filter/edit/deactivate pages for Payees (`/master-data/payees`), Wallets (`/master-data/wallets`), and Finance Categories (`/master-data/finance-categories`) with multi-attribute and audit (`created_by`, `created_at` date range) filtering.
- Added integration test suite (`tests/test_master_data_finance.py`).

## [7.0.0] - 2026-11-14
### Added
- Integrated 'Quick Note' card and fullscreen Markdown Editor launcher into the Desktop Quick Command Center (`app/templates/desktop/index.html`, `app/blueprints/desktop/routes.py`), sharing the exact same `_editor_modal.html` component as `/notes`.
- Added persistent `family_notes_data` Docker volume mapped to `/app/data/notes` in `docker-compose.yml` to preserve physical `.md` files across container rebuilds.
- Added end-to-end integration test verifying Desktop Quick Note modal rendering and capture workflow (`tests/test_notes.py`).

## [6.3.0] - 2026-11-14
### Added
- Enhanced the shared fullscreen Markdown Note Editor modal (`app/templates/notes/_editor_modal.html`) with a formatting toolbar (Bold, Italic, Strikethrough, H1–H3, Bullet/Numbered/Checklist items, Inline/Block Code, Blockquote, Table generator, Link, Divider).
- Added Write, Split View, and Preview modes with live debounced Markdown-to-HTML rendering (`/notes/preview`) and keyboard shortcuts (`Ctrl+S` to save, `Ctrl+B` bold, `Ctrl+I` italic).
- Added integration test verifying the Markdown toolbar and live preview rendering (`tests/test_notes.py`).

## [6.2.0] - 2026-11-14
### Added
- Added Family Notes blueprint (`app/blueprints/notes/`) with routes for card overview (`/notes/`), create/update (`/notes/save`), pin toggle (`/notes/<id>/pin`), `.md` file download (`/notes/<id>/download`), JSON editor API (`/notes/<id>/json`), and Markdown preview (`/notes/preview`).
- Added Notes overview template (`app/templates/notes/index.html`) with search, project, tag, and pinned filters, plus card download and pin controls.
- Added integration test suite (`tests/test_notes.py`) covering notes routes, `.md` downloads, and filtering.

## [6.1.0] - 2026-11-14
### Added
- Added `Note` model (`note_items`) and `note_tags` association table (`app/models/note.py`) linking Markdown notes to `TaskProject`, `GlobalTag`, and `User`.
- Registered 'Family Notes' (`/notes`) core application in `DEFAULT_CORE_APPS` (`app/cli.py`).
- Added hybrid Markdown file storage service (`app/services/note_service.py`) with automatic YAML frontmatter serialization (`title`, `project`, `tags`, `pinned`, `updated_at`), excerpt generation, pin toggling, and filtering.
- Added unit test suite (`tests/test_note_service.py`) verifying `.md` file lifecycle and filtering.

## [6.0.0] - 2026-11-13
### Added
- Updated random color generator (`randomizeColorInput` in `app/templates/tasks/index.html`) to generate colors across the full 24-bit RGB spectrum (`16,777,216` possible hex values) instead of a fixed palette.
- Added persistent Checklist Modal workflow across Task Workspace (`app/templates/tasks/list.html`) and Kanban Board (`app/templates/tasks/board.html`): adding, toggling, or deleting checklist steps automatically reopens the active checklist modal (`open_checklist` query parameter) until explicitly closed with the 'Done / Close' button.
- Added checklist item deletion button to Kanban Board checklist modals for feature parity with Task Workspace.
- Added integration test covering full-spectrum color generation and persistent checklist modal redirects (`tests/test_tasks.py`).

## [5.15.0] - 2026-11-13
### Added
- Added random color generator button (`bi-shuffle`) next to color pickers in Project and Global Tag creation/edit modals (`app/templates/tasks/index.html`).
- Replaced plain text Bootstrap icon class inputs with an interactive visual icon selector dropdown displaying the rendered icon, label, and class code (`app/templates/tasks/index.html`, `app/blueprints/desktop/routes.py`).
- Added integration test covering accented tag handling, visual icon picker, and random color generator UI (`tests/test_tasks.py`).

### Fixed
- Fixed special/accented character stripping in tag slugs (`slugify_tag` in `app/services/task_service.py`) using Unicode NFKD transliteration (e.g. `ajándék` -> `ajandek` instead of `ajndk`).
- Updated task and project tag badges to display the full accented `#{{ tag.name }}` instead of the ASCII `#{{ tag.slug }}` (`app/templates/tasks/index.html`, `app/templates/tasks/list.html`, `app/templates/tasks/board.html`).

## [5.14.0] - 2026-11-13
### Added
- Added automatic 5-second (`5000ms`) fade-out dismissal for global flash notifications in `app/templates/base.html` using Bootstrap 5 Alert instances.
- Added integration test verifying flash message auto-dismiss attributes and script rendering (`tests/test_desktop_rbac.py`).

## [5.13.0] - 2026-11-13
### Fixed
- Fixed `405 Method Not Allowed` error on user sign-out by supporting both `GET` and `POST` methods on `/logout` (`app/blueprints/auth/routes.py`) and including CSRF token in the Start menu sign-out form (`app/templates/base.html`).
- Fixed Shopping List selector dropdown (`Switch List`) clipping behind the filter glass-panel below it by elevating the header stacking context (`z-index: 1030`) in `app/templates/shopping/lists.html`.

## [5.12.0] - 2026-11-12
### Added
- Added 'My Preferences' (`/settings`) navigation link to the global Start menu in `app/templates/base.html` for quick access from any screen.
- Added integration test verifying Start menu preferences link rendering (`tests/test_user_preferences.py`).

## [5.11.0] - 2026-11-12
### Added
- Added Desktop 'Quick Command Center' mobile-first capture widget (`app/templates/desktop/index.html`) supporting instant task capture, quick expense entry, quick shopping list additions, and quick stock receipts with `next` URL redirect back to Desktop.
- Added quick shopping list item capture endpoint (`/shopping/lists/quick-add`) with automatic catalog item lookup/creation and default list fallback.
- Added quick inventory stock receipt endpoint (`/inventory/quick-receive`) with default storage bin fallback and pending review note tagging.
- Enhanced quick financial transaction capture (`/finance/transactions/quick-add`) to respect user defaults (`default_wallet_id`, `default_payee_id`, `default_category_id`) and `quick_transaction_pending` preference.
- Added comprehensive integration test suite (`tests/test_quick_command_center.py`) covering all four quick capture workflows.

### Fixed
- Resolved SQLAlchemy `AmbiguousForeignKeysError` between `User` and `TaskProject` / `ShoppingList` / `ShoppingListItem` by explicitly declaring `foreign_keys` on model relationships (`app/models/task.py`, `app/models/shopping.py`).

## [5.10.0] - 2026-11-11
### Added
- Added Desktop 'Quick Command Center' mobile-first capture widget supporting quick tasks, quick financial transactions, and quick shopping item additions with automatic redirect back to desktop (`next` parameter support).
- Added quick shopping item capture route (`/shopping/lists/quick-add`) and quick stock receipt route (`/inventory/quick-receive`).

## [5.10.0] - 2026-11-11
### Added
- Added Quick Task Capture route (`/tasks/quick-add`) and input bar on the Tasks Workspace.
- Integrated user default project fallback and automatic 'Pending Review' tag assignment when `quick_task_pending` preference is enabled.
- Added integration test for quick task capture (`tests/test_tasks.py`).

## [5.9.0] - 2026-11-11
### Added
- Added User Default Preferences and Quick Capture settings (`User` model extension with `default_wallet_id`, `default_project_id`, `default_shopping_list_id`, `default_bin_id`, `default_payee_id`, and `default_category_id`).
- Added Quick Capture Pending review rules (`quick_task_pending`, `quick_transaction_pending`, `quick_receive_pending`) to control whether quick captures start as pending review.
- Added User Settings management route (`/settings`) and template (`app/templates/auth/settings.html`).

## [5.7.1] - 2026-11-11
### Fixed
- test_task.py was checking for fix day, now checking dinamically

## [5.7.0] - 2026-11-10
### Added
- Added edit (`/finance/recurring/<id>/edit`) and delete (`/finance/recurring/<id>/delete`) routes and modals for Recurring Transaction Templates on the Finance dashboard.
- Added integration tests for recurring template editing and deletion (`tests/test_finance.py`).

## [5.6.3] - 2026-11-10
### Fixed
- Added global `@app.teardown_request` session cleanup and automatic transaction rollback in `app/__init__.py` to prevent broken SQLAlchemy sessions across Gunicorn workers.
- Added global error handlers for `IntegrityError` and `OperationalError` with automatic connection pool disposal (`db.engine.dispose()`) and user-friendly flash messages instead of raw 500 Internal Server Error pages.
- Tuned Gunicorn server in `docker-entrypoint.sh` to run with threaded workers (`--workers 2 --threads 4 --timeout 60`) and explicit stdout/stderr error logging.

## [5.6.2] - 2026-11-10
### Changed
- Refined Shopping Cart Checkout (`checkout_cart_items`) to group checked-out items by `FinanceCategory` instead of creating one split row per item.
- Included purchased item names and quantities in each category split's description (e.g., `"Milk 1L (2 pcs), Butter (1 pcs)"`) for easy reference while entering category totals.

## [5.6.1] - 2026-11-10
### Fixed
- Updated Shopping Cart Checkout (`checkout_cart_items`) to always create a pending multi-split Finance transaction when a wallet is selected, even when item unit prices and receipt total are omitted (`0.00`).
- Pre-populated individual `TransactionSplit` lines per checked-out item with their corresponding linked `FinanceCategory` and item name/quantity description for effortless post-shopping price detailing.
- Auto-selected the first active wallet in the Checkout modal when `default_wallet_id` is not set.
- Enhanced `edit_transaction` to automatically calculate `total_amount` from split amounts when detailing a `0.00` pending transaction.

## [5.6.0] - 2026-11-10
### Added
- Added complete **Finance Edit Suite**:
  - Wallet edit route and modal (`/finance/wallets/<id>/edit`).
  - Payee/Merchant edit route and modal (`/finance/payees/<id>/edit`).
  - Finance category edit route and modal (`/finance/categories/<id>/edit`).
  - Transaction and splits edit route and modal (`/finance/transactions/<id>/edit`).
- Added integration tests verifying wallet and transaction updates (`tests/test_finance.py`).

## [5.5.0] - 2026-11-10
### Added
- Added automatic and manual synchronization from Shopping `Store` to Finance `Payee` (`sync_stores_to_payees`).
- Adding or editing stores in the Shopping module automatically creates or updates linked merchant payees.
- Added `Sync Stores` button (`/finance/payees/sync-stores`) on the Finance dashboard.
- Added integration test verifying store-to-payee synchronization (`tests/test_finance.py`).

## [5.4.1] - 2026-11-10
### Fixed
- Fixed `UnboundLocalError` for `decorated_items` in `shopping.lists_workspace` route.
- Restored `"total_checked_out"` key in `checkout_cart_items()` summary dictionary for backward compatibility with existing service tests.

## [5.4.0] - 2026-11-10
### Added
- Integrated **Shopping Cart Checkout with Family Finance** (`/shopping/lists/<id>/checkout`).
- Added wallet selection, receipt total input, and foreign-currency wallet deduction override in the Shopping Checkout modal.
- Implemented automatic `Payee` resolution from the active `Store` and automatic multi-category `TransactionSplit` generation when item unit prices match the checkout total.
- Added end-to-end integration test verifying simultaneous Inventory putaway and split Finance expense recording (`tests/test_shopping.py`).

## [5.3.0] - 2026-11-09
### Added
- Added Desktop Finance Pulse widget displaying real-time multi-currency liquid net worth (operational vs. savings).
- Embedded monthly budget spending progress bar and pending review transaction alert badges directly on the desktop dashboard.
- Added integration test for desktop finance widget permissions and rendering (`tests/test_desktop_rbac.py`).

## [5.2.1] - 2026-11-09
### Changed
- Compacted Start menu popup by removing app names and text descriptions.
- Converted right column into a slim, icon-only quick launch grid (~300px total menu width) with tooltips and active state badges.

## [5.2.0] - 2026-11-09
### Added
- Implemented persistent, fixed bottom taskbar across all application views in `base.html`.
- Added global `inject_taskbar_apps` context processor to provide user-filtered accessible apps on every route.
- Added integration test verifying persistent taskbar rendering across endpoints (`tests/test_desktop_rbac.py`).
- Redesigned Start menu into a two-column layout with a vertical divider (`vr`):
  - Left column: User profile, Desktop shortcut, Admin Settings, Docs, and Logout.
  - Right column: Accessible core applications list with compact 32px icons, active highlight, and descriptions (excluding bookmarks).
- Kept bottom taskbar clean containing only Start button, Desktop shortcut, and digital clock.

## [5.1.0] - 2026-11-09
### Added
- Added automatic synchronization from `InventoryCategory` to `FinanceCategory` (`sync_inventory_categories_to_finance`).
- Adding or editing inventory categories automatically updates/creates corresponding linked `EXPENSE` finance categories.
- Added `Sync from Inventory` button (`/finance/categories/sync-inventory`) on the Finance dashboard.
- Added integration tests for inventory-to-finance category synchronization (`tests/test_finance.py`).

## [5.0.1] - 2026-11-09
### Fixed
- Added automatic schema migration in `ensure_schema_upgrades()` for `core_users.default_wallet_id` foreign key column on existing PostgreSQL deployments.

## [5.0.0] - 2026-11-09
### Added
- Completed the **Family Finance (`fin_`)** major milestone (`v5.0.0`).
- Added Executive Financial Dashboard on `/finance` displaying:
  - Multi-currency liquid net worth overview (operational vs. savings pockets).
  - Category budget performance meters (Planned vs. Actual with overspend progress indicators).
  - Pending review alerts with 1-click categorization routing.
- Added **Recurring Transactions Engine** (`/finance/recurring/add`, `/finance/recurring/generate`) supporting fixed/estimated monthly subscriptions and salaries.
- Added transaction categorization endpoint (`/finance/transactions/<id>/categorize`) for fast processing of unreviewed quick entries.
- Added comprehensive integration tests (`tests/test_finance.py`).

## [4.5.0] - 2026-11-08
### Added
- Added **Transactions & Splits Workspace** (`/finance/transactions`) and quick-entry bar (`/finance/transactions/quick-add`) for lightning-fast expense/income logging.
- Added detailed transaction modal supporting Payees, custom currency exchange/wallet amounts, and dynamic multi-row **Category Splits (tételsoros felosztás)** with client-side row cloning.
- Added integration tests for quick-entry and split transactions (`tests/test_finance.py`).

## [4.4.0] - 2026-11-08
### Added
- Created **`finance` Blueprint** (`/finance`) protected by `@require_permission("finance", "READ")` and `"WRITE"`.
- Built Wallets & Monthly Budget Dashboard (`app/templates/finance/index.html`) featuring multi-currency wallet balances, payees management, and zero-based budget planning with previous month cloning (`clone_budget`).
- Added integration tests for finance routes, wallet creation, payee setup, and budget plan persistence (`tests/test_finance.py`).

## [4.3.0] - 2026-11-08
### Added
- Implemented **Family Finance Service Layer** (`app/services/finance_service.py`).
- Added real-time wallet balance calculation (`get_wallet_current_balance`) accounting for initial balances, incomes, expenses, and multi-currency transfers.
- Added robust transaction creation (`create_transaction`) supporting EXPENSE, INCOME, and TRANSFER types with mandatory split sum validation.
- Added monthly budget management (`get_or_create_monthly_budget`), previous month budget cloning (`clone_budget_from_previous_month`), and performance analytics (`get_budget_performance`).
- Added comprehensive unit test suite for finance services (`tests/test_finance_service.py`).

## [4.2.1] - 2026-11-08
### Fixed
- Resolved SQLAlchemy circular foreign key drop warning (`use_alter=True`) between `core_users` and `fin_wallets`.

## [4.2.0] - 2026-11-08
### Added
- Introduced **Family Finance (`fin_`)** core data models:
  - `FinanceCategory` (`fin_categories`) for unified expense, income, and saving budget categories.
  - `Wallet` (`fin_wallets`) for multi-currency pockets with `is_budget_included` and `core_users.default_wallet_id`.
  - `Payee` (`fin_payees`) for transaction merchants, employers, and utilities.
  - `MonthlyBudget` & `BudgetLine` (`fin_monthly_budgets`, `fin_budget_lines`) for monthly spending plans.
  - `Transaction` & `TransactionSplit` (`fin_transactions`, `fin_transaction_splits`) supporting split transactions and quick-entry tracking.
  - `RecurringTransaction` (`fin_recurring_transactions`) for fixed/estimated recurring income/expenses.
- Seeded `Family Finance` core application icon and added comprehensive unit tests (`tests/test_finance.py`).

## [4.1.0] - 2026-11-08
### Added
- Added complete edit endpoints and modals for Inventory Master Data:
  - `POST /inventory/locations/<id>/edit` (name, icon).
  - `POST /inventory/bins/<id>/edit` (name, active status).
  - `POST /inventory/categories/<id>/edit` (name, color code).
  - `POST /inventory/items/<id>/edit` (name, SKU, category, unit, bin, min quantity, notes, stocked flag).
- Added UI edit buttons and Bootstrap modals across all master data tables on `/inventory`.
- Added automated integration tests for location, bin, category, and catalog item edit routes (`tests/test_inventory.py`).

## [4.0.0] - 2026-11-08
### Added
- Completed the **Shopping List & Multi-Store Aisle Routing (`shop_`)** major release (`v4.0.0`).
- Added interactive **In-Store Shopping Lists Workspace** (`/shopping/lists`) featuring "Where am I?" store filtering, automatic walk-through aisle ordering (`aisle_order` -> alphabetical), and a `Show/Hide Uncategorized` switch.
- Added 1-click **Import Low-Stock** button to pull inventory shortages onto any shopping list.
- Added **Checkout & Putaway** workflow (`/shopping/lists/<id>/checkout`) that automatically receives `is_stocked=True` cart items into Inventory bins while completing `is_stocked=False` items.
- Added end-to-end integration tests for In-Store filtering and cart checkout (`tests/test_shopping.py`).

## [3.4.0] - 2026-11-08
### Added
- Added Unified Item Catalog UI (`/shopping/catalog`) and `is_stocked` toggle route (`/inventory/items/<id>/toggle-stocked`).
- Filtered `/inventory/stock` receipt item selector to show only `is_stocked=True` items while keeping all items available for shopping lists.
- Added reusable client-side searchable select filter component (`app/templates/components/_searchable_select.html`) for large item lists.
- Added integration tests for unified catalog creation and inventory receipt filtering (`tests/test_shopping.py`).

## [3.3.0] - 2026-11-08
### Added
- Created `shopping` Blueprint (`/shopping`) protected by `@require_permission("shopping", "READ")` and `"WRITE"`.
- Built Stores & Aisle Routing dashboard (`app/templates/shopping/stores.html`) to manage multi-country stores, currencies, and custom walk-through aisle sequences (`aisle_order`).
- Added integration tests for shopping store routes and country/currency selection (`tests/test_shopping.py`).

## [3.2.0] - 2026-11-08
### Added
- Implemented Shopping & Store Service Layer (`app/services/shopping_service.py`).
- Added store category walk-through routing (`set_store_category_order`) and intelligent In-Store list query (`query_shopping_list_items`) sorting by `(aisle_order ASC, category.name ASC, item.name ASC)` with `include_uncategorized` toggle.
- Enforced `is_stocked` validation in `inventory_service.receive_stock` and `get_low_stock_alerts`.
- Added 1-click Low-Stock to Shopping List import (`import_low_stock_to_list`) and Cart-to-Inventory automatic putaway (`checkout_cart_items`).
- Added unit test suite for store routing and shopping service (`tests/test_shopping_service.py`).

## [3.1.0] - 2026-11-08
### Added
- Added `Currency` (`core_currencies`) and `Country` (`core_countries`) models with idempotent JSON seeding (`app/data/currencies.json`, `app/data/countries.json`).
- Added `Store` (`core_stores`), `StoreCategory` (`shop_store_categories` with customizable `aisle_order`), `ShoppingList` (`shop_lists`), and `ShoppingListItem` (`shop_list_items`) models.
- Extended `InventoryItem` (`inv_items`) with `is_stocked` boolean flag and automatic non-destructive schema migration (`ensure_schema_upgrades`) in `flask admin init-db`.
- Seeded `Shopping List` core application icon and added unit tests (`tests/test_shopping.py`).

## [3.0.0] - 2026-11-08
### Added
- Completed the **Task Manager (`task_`) & Global Tags (`core_tags`)** major release (`v3.0.0`).
- Added 4-column visual **Kanban Board** (`/tasks/board`) with per-column estimated time totals, quick status transition buttons, and checklist modals.
- Added combined multi-criteria filtering (`query_filtered_tasks`) across Project/Inbox, Assignee (`My Tasks` / `Unassigned`), Global Tag (`#slug`), Priority, and Status.
- Added **Overdue** and **Due Today** deadline alert banners (`get_task_deadline_alerts`) to the Task Workspace and Kanban Board.
- Added automated integration tests for Kanban board rendering, tag filtering, and deadline alerts (`tests/test_tasks.py`).

## [2.4.0] - 2026-11-08
### Added
- Added interactive Task Workspace (`/tasks/list`) supporting task creation, editing, quick status transitions, and project/status filtering.
- Added flexible planned time frame input (minutes, hours, days) with automatic conversion (`convert_to_minutes`).
- Added interactive subtask checklist modal (`/tasks/items/<id>/subtasks/add`, toggle, and delete routes).
- Added integration tests for task workspace routes, duration conversion, checklists, and recurring task completion (`tests/test_tasks.py`).

## [2.3.0] - 2026-11-08
### Added
- Created `tasks` Blueprint (`/tasks`) protected by `@require_permission("tasks", "READ")` and `"WRITE"`.
- Built Projects & Global Tags dashboard (`app/templates/tasks/index.html`) featuring project progress bars, remaining estimated time summaries, and inline global tag creation.
- Added integration tests for `/tasks` project and global tag routes (`tests/test_tasks.py`).

## [2.2.0] - 2026-11-08
### Added
- Implemented Task & Global Tag Service Layer (`app/services/task_service.py`).
- Added idempotent global tag creation and inline comma-separated tag resolution.
- Added project completion percentage and remaining estimated minutes calculation (`get_project_progress`).
- Added dual recurrence engine: spawns next task instance on completion (`DONE`) and automatically generates catch-up instances for overdue unfinished recurring tasks (`spawn_due_recurring_tasks`).
- Added unit test suite for task service operations (`tests/test_task_service.py`).

## [2.1.0] - 2026-11-07
### Added
- Introduced Global Tags model (`core_tags`) for cross-application tagging.
- Introduced Task Manager database models (`task_projects`, `task_items`, `task_subtasks`) supporting estimated time frames, recurrence rules, and checklist subtasks.
- Seeded `Task Manager` core application icon during `flask admin init-db`.
- Added automated unit tests for tasks, projects, and subtasks (`tests/test_tasks.py`).

## [2.0.0] - 2026-11-07
### Added
- Completed the **Inventory Management (`inv_`)** application module (`v2.0.0` major release).
- Added Low-Stock Alerts (`total_quantity <= min_quantity`) and FEFO Expiration Alerts (expired and expiring within 14 days) to the Stock Dashboard (`/inventory/stock`).
- Added searchable and filterable **Transaction History** audit log (`/inventory/history`) and physical stock count adjustment (`ADJUST`) modal.
- Added automated unit and integration tests for low-stock calculation, expiry tracking, and audit log filtering.

## [1.1.0] - 2026-11-07
### Added
- Inventory module database models (`inv_locations`, `inv_bins`, `inv_categories`, `inv_units`, `inv_items`, `inv_batches`, `inv_transactions`).
- Seeding of default units of measure (`pcs`, `kg`, `g`, `l`, `ml`, `pack`, `box`) and the `inventory` core application icon during `flask admin init-db`.

## [1.0.2] - 2026-11-06
### Fixed
- Moved all dynamic edit modals (`editUserModal`, `editAppModal`, `editBookmarkModal`) outside `.glass-panel` and `.table-responsive` containers to prevent CSS `backdrop-filter` stacking-context clipping and backdrop freeze.
- Enabled SQLAlchemy `pool_pre_ping` and `pool_recycle` in `app/config.py` to prevent intermittent 500 Internal Server Errors across Gunicorn workers.

## [1.0.1] - 2026-11-06
### Fixed
- Hardened user creation in `/admin/users/create` with case-insensitive duplicate username validation, explicit boolean switch parsing (`_is_truthy`), and `IntegrityError` session rollback protection to prevent 500 Internal Server Errors when creating Admin accounts.
- Resolved `UserMixin.is_active` property shadowing on the `User` model (`app/models/user.py`).

## [1.0.0] - 2026-11-06
### Added
- Custom themed Web OS error pages (`403 Access Denied` and `404 Page Not Found`) with error handlers in `app/__init__.py`.
- `LICENSE` (MIT) and production-ready `README.md` documentation for GitHub publication and forking.
- Completed Core Platform v1.0.0 milestone (Authentication, Personalizable Web OS Desktop, RBAC Permission Engine, Admin & Settings App, and Markdown Documentation Viewer).

## [0.5.0] - 2026-11-06
### Added
- Built-in Documentation application (`/docs` and `/docs/<slug>`) protected by `@require_permission("docs", "READ")`.
- Dynamic Markdown discovery and HTML rendering (`fenced_code`, `tables`, `toc`) from the repository's `/docs/*.md` files (`SPECIFICATION.md`, `ARCHITECTURE.md`, `SETUP.md`, `CHANGELOG.md`).
- GitHub Actions CI workflow (`.github/workflows/ci.yml`) running `pytest` with coverage reporting on push and pull requests.
- Automated test suite for the Documentation module (`tests/test_docs.py`).

## [0.4.0] - 2026-11-05
### Added
- Admin & Settings application blueprint (`/admin`) restricted via `@admin_required`.
- User Management UI and endpoints (list, create, edit profile, password reset, active/admin status toggles, and self-lockout protection).
- Application & Shared Link Registry (create, edit, and delete internal modules or shared external shortcuts, with deletion protection for core system apps `admin` and `docs`).
- Interactive RBAC Permission Matrix allowing bulk assignment of `NONE` (0), `READ` (1), and `WRITE` (2) access levels per user and application.
- Automated test suite for Admin & Settings functionality (`tests/test_admin.py`).

## [0.3.0] - 2026-11-05
### Added
- `Application` (`core_applications`), `Permission` (`core_permissions`), and `UserBookmark` (`core_user_bookmarks`) database models.
- Role-Based Access Control (RBAC) decorators (`@admin_required`, `@require_permission`) with automatic `WRITE` enforcement on mutating HTTP requests.
- Automatic seeding of built-in core applications (`admin`, `docs`) during `flask admin init-db`.
- Customizable "Web OS" Desktop interface with permission-filtered system app icons, private user bookmarks CRUD (`add`, `edit`, `delete`), new-tab launching (`target="_blank"`), and 5 selectable desktop themes.
- Comprehensive RBAC and Desktop test suite (`tests/test_desktop_rbac.py`).

## [0.2.0] - 2026-11-04
### Added
- `User` database model (`core_users` table) with salted password hashing (`Werkzeug`).
- Automatic initial Admin bootstrap (`ensure_initial_admin`) from `.env` variables and `flask admin` CLI commands (`init-db`, `create-user`).
- Authentication blueprint (`/login`, `/logout`, `/change-password`) and protected Desktop landing route (`/`).
- Bootstrap 5 dark-mode Web OS login screen, bottom taskbar, and password change modal.
- Automated authentication and CLI test suite (`tests/test_auth.py`).

## [0.1.1] - 2026-11-04
### Fixed
- Resolved `ModuleNotFoundError: No module named 'app'` when invoking `pytest` directly by adding `pythonpath = ["."]` to `pyproject.toml`.

## [0.1.0] - 2026-11-04
### Added
- Initial project structure using Flask Application Factory pattern (`app/__init__.py`, `app/config.py`, `app/extensions.py`).
- Healthcheck endpoint (`GET /health`) returning service status and version metadata.
- Production-ready `Dockerfile` with Gunicorn and non-root user execution.
- `docker-compose.yml` supporting connection to an existing host PostgreSQL server by default, plus an optional `standalone` profile for self-contained deployments.
- `pytest` test suite and fixtures (`tests/conftest.py`, `tests/test_factory.py`).
