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
