# family-app — System Specification (v10.0.0)

## 1. Project Overview
`family-app` is a self-hosted, multi-user, modular Family ERP & Web OS built around a desktop-like interface with a bottom taskbar, Start Menu, Quick Command Center, and unified PostgreSQL database.

* **Primary Goal:** Centralize daily household operations (Inventory, Shopping, Finance, Tasks, Notes, Official Documents, Calendar, and Weather) with tight cross-module automation.
* **Language Policy:** Clean English source codebase (`en` default) with full `Flask-Babel` internationalization (`en` and `hu` selectable per user).

## 2. Technology Stack
* **Backend:** Python 3.12+, Flask (Application Factory + 14 Modular Blueprints), Gunicorn WSGI
* **Database & ORM:** PostgreSQL 16 (standalone Docker Compose stack), Flask-SQLAlchemy, Flask-Migrate
* **Authentication & Security:** Flask-Login, Werkzeug salted password hashing, Flask-WTF CSRF, `ProxyFix`, strict production `SECRET_KEY` guard, per-app RBAC (`NONE`, `READ`, `WRITE`)
* **Frontend:** Jinja2 templates, Bootstrap 5, Bootstrap Icons, Chart.js 4, Vanilla JavaScript
* **Internationalization:** Flask-Babel (`gettext` `.po`/`.mo`)
* **Testing & CI:** `pytest`, `pytest-cov`, GitHub Actions CI

## 3. Core Platform Requirements
* **Login-First Security:** No public registration; Administrators manage users and granular module permissions in `/admin`.
* **Evening Review / Inbox (`/inbox`):** Unified queue for triaging quick-captured expenses, tasks, notes, uncategorized items, expiring documents, and missing/expired stock dates.
* **Backup & Restore (`/admin/backups`):** Selective CSV + physical file bundle ZIP export, 2-step Dry-Run inspection, atomic Merge/Upsert and Replace/Restore import modes, Zip-Slip protection, and CLI automation.
