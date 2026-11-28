# family-app

A self-hosted, multi-user **Family ERP & Web OS** built with **Python 3.12**, **Flask**, **SQLAlchemy**, **PostgreSQL**, **Bootstrap 5**, and **Flask-Babel** (English default + Hungarian).

Designed both for real everyday household management and as a clean, modular, Docker-first portfolio project.

---

## Modules & Features (v10.0.0)

| Module | Route | Highlights |
| :--- | :--- | :--- |
| **Web OS Desktop & QCC** | `/` | Tile launcher, bottom taskbar with Start Menu & active app submenus, personal bookmarks, 5 themes, **Quick Command Center** (4 mobile-first capture cards), **Next 7 Days** calendar & **Finance Pulse** widgets. |
| **Evening Review / Inbox** | `/inbox` | Single-screen triage for pending quick expenses, unassigned tasks/notes, uncategorized items, expiring documents, and missing/expired stock batches. |
| **Home Inventory** | `/inventory` | Multi-location rooms & storage bins, FEFO expiration tracking, multi-expiry stock receiving & batch splitting, transfers, physical **Bin Stocktake & Reconciliation**, and full audit log. |
| **Shopping & Aisle Routing** | `/shopping` | Multi-country/multi-currency stores, interactive walk-through aisle ordering, 1-click low-stock import, in-store cart mode, checkout → inventory putaway + automatic finance split logging. |
| **Family Finance** | `/finance` | Multi-currency wallets (operational vs. savings), payees synced with stores, zero-based monthly budgets (with month cloning), itemized transaction splits, recurring templates, and receipt attachments. |
| **Projects & Tasks** | `/tasks` | 4-column Kanban board, task workspace, overdue/due-today alerts, recurring tasks, persistent checklists, time estimates, and shared global tags. |
| **Family Notes** | `/notes` | Hybrid DB + physical `.md` files with YAML frontmatter, fullscreen Markdown editor (Write / Split / Preview), formatting toolbar, `Ctrl+S` AJAX background save, and `.md` export. |
| **Documents Vault** | `/documents` | Official IDs, contracts, warranties with expiry tracking, two file groups (viewable PDF/image scans + download-only attachments), 1-click ZIP bundle export, renewal workflow, and reminder tasks. |
| **Family Calendar** | `/calendar` | Month grid & 30-day Agenda aggregating 6 toggleable layers (Events, Tasks, Document Expiries, Finance Bills, Stock Expiries, Hungarian Public Holidays), recurring events, and `.ics` export. |
| **30-Day Weather Widget** | Taskbar | API-key-free Open-Meteo integration: taskbar current weather button, 14-day numerical forecast + 16-day 5-year historical climatology average, multi-axis hourly & 30-day Chart.js graphs, DB cache, and city search history. |
| **Master Data Hub** | `/master-data` | Centralized governance, multi-criteria filtering, and safe soft-deactivation across 15 master data entities + inline `+` quick-create API. |
| **Admin, RBAC & Backup** | `/admin` | User management, `NONE / READ / WRITE` permission matrix, **Backup & Restore Manager** (selective UTF-8 BOM CSV + file bundle ZIP export, 2-step Dry-Run Merge/Replace import, CLI backup), and in-app `/docs` viewer. |

---

## Quick Start (Docker Compose — Standalone PostgreSQL)

1. **Clone the repository and create `.env`:**
   ```bash
   git clone https://github.com/<your-username>/family-app.git
   cd family-app
   cp .env.example .env
   ```
2. **Generate a strong `SECRET_KEY` and configure `.env`:**
   ```bash
   python3 -c "import secrets; print(secrets.token_hex(32))"
   ```
   Edit `.env` and set `SECRET_KEY`, `POSTGRES_PASSWORD`, `INITIAL_ADMIN_USER`, and `INITIAL_ADMIN_PASSWORD`.
3. **Build and launch:**
   ```bash
   docker compose up -d --build
   ```
4. **Verify health:**
   ```bash
   curl http://localhost:5000/health
   ```
   Open `http://localhost:5000` in your browser and sign in with your initial admin credentials.

### Persistent Data Paths
* **PostgreSQL database:** Docker named volume `family_pgdata`
* **Markdown notes:** `./data/notes`
* **General attachments (receipts, product photos):** `./instance/attachments`
* **Documents Vault scans & files:** `./instance/documents`

---

## CLI Commands (Backup & Admin)

```bash
# Export a full backup ZIP (all CSV tables + attachments/documents/notes)
docker exec family-app flask --app wsgi:app admin backup-export --output /app/instance/backup.zip

# Export database tables only (fast, lightweight ZIP)
docker exec family-app flask --app wsgi:app admin backup-export --output /app/instance/db_only.zip --db-only

# Create an additional user from CLI
docker exec family-app flask --app wsgi:app admin create-user --username anna --password secretpass --name Anna
```

---

## Local Development & Automated Testing

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pybabel compile -d app/translations
pytest --cov=app
```

---

## Versioning (`X.Y.Z`)
* **Major (`X`):** Platform milestone or major architectural/module release (`v10.0.0` = First Public Beta Release).
* **Minor (`Y`):** New features or enhancements to existing modules.
* **Patch (`Z`):** Bug fixes, security hardening, and maintenance updates.

## License
Released under the [MIT License](LICENSE).
