# Architecture Overview (v10.0.0)

`family-app` uses the **Flask Application Factory** pattern with modular Blueprints, a dedicated service layer, a unified PostgreSQL database, and physical file storage for attachments, document scans, and Markdown notes.

## 1. Directory Structure

```text
app/
├── __init__.py          # Application factory, ProxyFix, Babel, context processors, /health
├── config.py            # Development / Testing / Production configuration classes
├── extensions.py        # SQLAlchemy, Migrate, LoginManager, CSRFProtect, Babel
├── decorators.py        # @admin_required and @app_access_required(slug) RBAC guards
├── cli.py               # Idempotent init-db, schema upgrades, seeders, and backup-export CLI
├── models/              # Domain SQLAlchemy models (prefixed tables: core_, inv_, shop_, fin_, task_, note_, doc_, cal_, weather_)
├── services/            # Business logic layer (inventory, shopping, finance, tasks, notes, documents, calendar, weather, attachments, backup)
├── blueprints/          # 14 modular Flask Blueprints
│   ├── auth/            # Login, logout, password change, user preferences & language
│   ├── desktop/         # Web OS Desktop, Quick Command Center, Evening Review / Inbox, bookmarks, themes
│   ├── inventory/       # Stock dashboard, master data, bin stocktake, transaction history
│   ├── shopping/        # Shopping lists, store aisle routing, unified item catalog, checkout
│   ├── finance/         # Wallets, monthly budgets, transactions & splits, recurring templates
│   ├── tasks/           # Kanban board, task list, projects, global tags, checklists
│   ├── notes/           # Family Notes UI, fullscreen Markdown editor, AJAX save & preview
│   ├── documents/       # Documents Vault, dual file groups, ZIP download, renewal workflow
│   ├── calendar/        # 6-layer unified calendar (Month & Agenda), .ics export
│   ├── weather/         # Open-Meteo JSON APIs (current, geocode, 30-day forecast, history)
│   ├── attachments/     # Shared file upload, inline preview, download, rename, delete
│   ├── master_data/     # Centralized 15-entity Master Data Hub & inline quick-create API
│   ├── admin/           # Users, RBAC Permission Matrix, system settings, Backup & Restore Manager
│   └── docs/            # Dynamic Markdown renderer for /docs/*.md
├── templates/           # Jinja2 templates + reusable macro components (_searchable_select, _attachment_modal, _weather_modal)
└── translations/        # Flask-Babel gettext catalogs (en source + hu translations)
```

## 2. Database Design
All modules share a single PostgreSQL database with strict table prefixes (`core_`, `inv_`, `shop_`, `fin_`, `task_`, `note_`, `doc_`, `cal_`, `weather_`) enabling cross-module integration:
* **Shopping → Inventory → Finance:** Checking out a shopping cart automatically posts stock receipts into Inventory and records a categorized/split expense in Finance.
* **Cross-module Global Tags (`core_tags`):** Shared across Projects, Tasks, Notes, Documents, Calendar Events, Stores, Shopping Lists, and Finance Transactions.
* **Unified Calendar Aggregation:** Dynamically overlays native events with Task deadlines, Document expiries, Recurring Finance bills, Stock expirations, and Hungarian public holidays.

## 3. Internationalization (i18n)
Powered by `Flask-Babel`:
* Source strings in Python, Jinja2 templates, and inline JS dictionaries are written in clean English (`en` default).
* Users select their preferred display language (`en` / `hu`) in `/settings`.
* Weather caches remain language-neutral and localize on read.

## 4. Backup & Restore Architecture
`app/services/backup_service.py` performs schema-introspected exports into semicolon-delimited UTF-8 BOM CSVs ordered topologically alongside `manifest.json` and 3 physical file bundles (`attachments`, `documents`, `notes`). Imports run a non-destructive Dry-Run preview first, enforce Zip-Slip containment, handle circular `core_users` preference FKs in 2 phases, execute database writes atomically, and resynchronize PostgreSQL serial sequences via `setval()`.
