# Family App Suite — Architecture & User Guide (v8.0.0)

Welcome to **family-app v8.0.0**, a modular, self-hosted Family ERP & Web OS built with Flask, SQLAlchemy, Bootstrap 5, and PostgreSQL.

## Core Modules & Capabilities (v8.0.0)

1. **Web Desktop & Quick Command Center (`/`)**:
   - Mobile-first capture cards for **Quick Task**, **Quick Expense**, **Quick Shopping Item**, and **Quick Note** powered by the reusable **Searchable Select (`+`)** component.
   - Clean bottom taskbar with a two-column **Start Menu** (`v8.0.0` version badge, **Add Bookmark**, **Theme Settings**) and a dynamic **Active Application Dropup Menu** next to the Desktop button.
2. **Evening Review & Pending Inbox (`/inbox`)**:
   - Centralized one-click workspace to categorize and approve pending quick expenses, assign Inbox tasks to projects, and link unassigned Markdown notes.
3. **Centralized Master Data Hub (`/master-data`)**:
   - Unified lifecycle (`is_active`), audit (`created_by`, `created_at` date range), and multi-attribute filtering across all **13 master data entities** (Payees, Wallets, Finance Categories, Catalog Items, Inventory Categories, Storage Locations, Storage Bins, Units of Measure, Stores, Countries, Currencies, Projects, and Global Tags).
4. **Centralized File Attachments (`/attachments`)**:
   - Attach PDF receipts, invoices, warranty cards, and photos to **Finance Transactions**, **Inventory Catalog Items**, and **Tasks** with inline browser preview, download, rename, and deletion.
5. **Projects, Kanban Board & Tasks (`/tasks/board`)**:
   - 4-column Kanban Board landing page with clickable **Overdue** and **Due Today** alerts, per-card edit and attachment modals, persistent checklists, and context-preserving (`next`) navigation.
6. **Family Notes (`/notes`)**:
   - Hybrid database + physical `.md` file storage with YAML frontmatter, formatting toolbar, Split/Preview modes, and background `Ctrl+S` AJAX saving without closing the editor modal.

# family-app — System Specification (v1.0.0)

## 1. Project Overview
`family-app` is a self-hosted, multi-user, modular web application suite designed around a "Web OS" (Windows desktop-like) interface.
- **Primary Goal:** Provide a unified platform for family/household applications (Inventory, Shopping List, Expense Tracker, Task Manager, etc.) sharing a single PostgreSQL database for seamless cross-app data integration.
- **Secondary Goal:** Serve as a clean, well-tested, open-source portfolio project on GitHub that anyone can easily fork and deploy via Docker.
- **Language Policy:** All code, comments, database schemas, documentation, Git commits, and UI elements are strictly in **English**.

## 2. Technology Stack
- **Backend:** Python 3.12+, Flask (Application Factory + Modular Blueprints)
- **Database & ORM:** PostgreSQL, Flask-SQLAlchemy, Flask-Migrate (Alembic)
- **Authentication & Security:** Flask-Login, Werkzeug salted password hashing, Flask-WTF CSRF protection
- **Frontend:** Jinja2 templates, Bootstrap 5, Bootstrap Icons, Vanilla JavaScript
- **Documentation Engine:** Python-Markdown (renders `/docs/*.md` files inside the Documentation App)
- **Testing & CI:** `pytest`, `pytest-cov`, GitHub Actions CI
- **Deployment:** Docker (`Dockerfile` + `docker-compose.yml` with Gunicorn WSGI server)

## 3. Versioning Strategy (X.Y.Z)
- **X (Major / New App):** Incremented when a complete new application module is added (`1.0.0` = Core Platform; `2.0.0` = First functional family app).
- **Y (Minor / Feature):** Incremented when new features or enhancements are added to existing modules.
- **Z (Patch / Bugfix):** Incremented for bug fixes, security patches, or minor maintenance.

## 4. Role-Based Access Control (RBAC)
- **Global Administrator (`is_admin = True`):** Full access to `/admin` and automatic `WRITE` permission across all registered applications.
- **Standard Users (`is_admin = False`):**
  - `0 — NONE`: App icon is hidden from Desktop; direct URL access returns `403 Forbidden`.
  - `1 — READ`: App icon is visible on Desktop (`Read-Only` badge); `GET` requests are allowed, while mutating methods (`POST`, `PUT`, `PATCH`, `DELETE`) are blocked with `403 Forbidden`.
  - `2 — WRITE`: Full read and write access to the application.
