# family-app — Development & DevOps Workflow (v10.0.1+)

This document defines the end-to-end lifecycle of `family-app`, from local development (`dev`) through GitHub Actions CI and releases to production (`prod`) deployment and rollback.

---

## 1. Environment Isolation

Both environments can run side-by-side on the same Docker host with full network, container, database volume, and file isolation via `COMPOSE_PROJECT_NAME`:

| Aspect | Development (`dev`) | Production (`prod`) |
| :--- | :--- | :--- |
| **Directory (example)** | `~/dev/family-app` | `/opt/docker/family-app` |
| **`COMPOSE_PROJECT_NAME`** | `family-app-dev` | `family-app-prod` |
| **Containers** | `family-app-dev`, `family-app-dev-db` | `family-app-prod`, `family-app-prod-db` |
| **PostgreSQL Volume** | `family-app-dev_family_pgdata` | `family-app-prod_family_pgdata` |
| **Bind-Mounted Files** | `./data/notes`, `./instance/attachments`, `./instance/documents` | `./data/notes`, `./instance/attachments`, `./instance/documents` |
| **Host Port (example)** | `5550` (direct) | `5560` (behind HTTPS reverse proxy) |
| **Flask Mode** | `FLASK_ENV=development` | `FLASK_ENV=production` |
| **Git Checkout** | Working branches (`feat/...`, `fix/...`, `main`) | Pinned release **Git Tag** (`v10.0.1`, `v10.1.0`, ...) |

### Golden Rules
1. **Never edit source code directly in the production directory** (only the Git-ignored `.env` file lives locally). All changes flow from `dev` to `prod` via GitHub.
2. **Never run `docker compose down -v` in production** — the `-v` flag permanently deletes the PostgreSQL data volume.
3. **Never commit `.env`, `instance/`, `data/`, or `backups/` to Git.**
4. **Never push directly to `main`** — every change goes through a branch, passes GitHub Actions CI, and is merged via Pull Request.

---

## 2. Versioning (SemVer) & Naming Conventions

### Semantic Versioning (`MAJOR.MINOR.PATCH`)
* **PATCH (`10.0.1` -> `10.0.2`):** Bug fixes, UI polish, translation fixes, and security/config hardening.
* **MINOR (`10.0.1` -> `10.1.0`):** Backwards-compatible new features or enhancements to existing modules.
* **MAJOR (`10.x.y` -> `11.0.0`):** Major platform milestones or breaking architectural changes.
* *Note:* Pure documentation updates (`docs/...`) can be merged to `main` without bumping the application version or creating a new release tag.

### Branch Naming
* `feat/<short-slug>` — new feature (e.g., `feat/calendar-weather-icons`)
* `fix/<short-slug>` — bug fix (e.g., `fix/init-db-seed-order`)
* `refactor/<short-slug>` — internal cleanup with no behavior change
* `docs/<short-slug>` — documentation updates only
* `chore/<short-slug>` — Docker, CI, dependencies, maintenance

### Conventional Commits
```text
<type>(<scope>): <short imperative summary> (vX.Y.Z)
```
Examples:
* `fix(cli,docker): seed countries/currencies before initial admin (v10.0.1)`
* `feat(calendar,weather): display forecast icons in monthly grid (v10.1.0)`
* `docs(workflow): add English DevOps release and deployment guide`

---

## 3. Standard Release Lifecycle (Dev -> GitHub -> Prod)

### Phase 1: Start from an Up-to-Date `main` (`dev`)
```bash
cd ~/dev/family-app
git switch main
git pull origin main
git switch -c feat/my-feature   # or fix/my-bugfix
```

### Phase 2: Implement, Translate & Test Locally (`dev`)
1. Implement changes using clean English source strings (`_(...)`) in Python and Jinja2 templates.
2. Add Hungarian translations to `app/translations/hu/LC_MESSAGES/messages.po` and compile catalogs:
   ```bash
   source .venv/bin/activate
   pybabel compile -d app/translations
   ```
3. Add or update `pytest` coverage and run the full test suite:
   ```bash
   pytest --cov=app
   ```
4. **Verify against real PostgreSQL 16 in the `dev` Docker stack:**
   ```bash
   docker compose up -d --build
   docker logs --tail=30 family-app-dev
   curl [http://127.0.0.1:5550/health](http://127.0.0.1:5550/health)
   ```
   *(Critical for schema or SQL changes: `pytest` runs on SQLite, while Docker runs PostgreSQL 16.)*

### Phase 3: Version Bump & Changelog (`dev`)
When the feature or fix is ready for release (skip for `docs/`-only PRs):
```bash
sed -i 's/10.0.1/10.0.2/g' pyproject.toml app/config.py tests/test_factory.py tests/test_v1000_release_hardening.py
```
Update `docs/CHANGELOG.md` (and `README.md` / `docs/ARCHITECTURE.md` / `.env.example` if applicable), then re-run:
```bash
pybabel compile -d app/translations && pytest --cov=app
```

### Phase 4: Commit, Push & Pull Request (GitHub CI)
```bash
git status
git diff --stat
git add .
git commit -m "feat(scope): concise description (v10.0.2)"
git push -u origin feat/my-feature
```
1. Open a **Pull Request** on GitHub targeting `main`.
2. Review your own diff in the **Files changed** tab.
3. Wait for the required **`pytest`** GitHub Actions check to pass.
4. Click **Merge pull request** (GitHub automatically deletes the remote head branch if enabled).

### Phase 5: Tag & GitHub Release
```bash
cd ~/dev/family-app
git switch main
git pull origin main
git branch -d feat/my-feature

git tag -a v10.0.2 -m "Release v10.0.2: short summary"
git push origin v10.0.2
```
Create a corresponding **GitHub Release** from tag `v10.0.2` using the `docs/CHANGELOG.md` entry.

### Phase 6: Production Deployment (`prod`)

#### A. Pre-Upgrade Backup (Mandatory Best Practice)
Either download a **Full Backup** from **Admin -> Backup & Restore**, or run via CLI:
```bash
mkdir -p /opt/docker/family-app/backups
docker exec family-app-prod flask --app wsgi:app admin backup-export --output /tmp/pre_upgrade.zip
docker cp family-app-prod:/tmp/pre_upgrade.zip \
  /opt/docker/family-app/backups/family-app_pre_v10.0.2_$(date +%Y%m%d_%H%M).zip
docker exec family-app-prod rm -f /tmp/pre_upgrade.zip
```

#### B. Checkout Release Tag & Rebuild
```bash
cd /opt/docker/family-app
git fetch --tags
git checkout v10.0.2
docker compose up -d --build
```

#### C. Post-Deploy Verification
```bash
sleep 6
docker compose ps
docker logs --tail=30 family-app-prod
curl [http://127.0.0.1:5560/health](http://127.0.0.1:5560/health)
```
Confirm both containers report `healthy`, `/health` returns the new version with `"environment": "production"`, and the web UI works through your reverse proxy.

---

## 4. Urgent Production Hotfix Flow

If you are midway through a feature branch in `dev` when a production bug requires an immediate fix:

```bash
# 1. Save work-in-progress on the current feature branch
cd ~/dev/family-app
git stash push -u -m "WIP: current feature"

# 2. Branch cleanly from main
git switch main
git pull origin main
git switch -c fix/urgent-bug

# 3. Fix, test, bump PATCH version, open PR -> Merge -> Tag -> Deploy to prod

# 4. Resume the feature branch with the hotfix merged in
git switch feat/my-feature
git merge main
git stash pop
```

---

## 5. Rollback Strategy

* **Code-only regression (database data intact):**
  ```bash
  cd /opt/docker/family-app
  git checkout v10.0.1
  docker compose up -d --build
  curl [http://127.0.0.1:5560/health](http://127.0.0.1:5560/health)
  ```
* **Database or file state rollback required:**
  1. Check out and rebuild the previous stable tag (`v10.0.1`) as above.
  2. Open **Admin -> Backup & Restore** in the UI.
  3. Upload the pre-upgrade `.zip` archive created in Phase 6A and run **Replace / Restore**.

---

## 6. Database Schema Changes

`docker-entrypoint.sh` runs `flask --app wsgi:app admin init-db` on every container start:
* **New tables** are created automatically via `db.create_all()`.
* **New columns on existing tables** must be added idempotently inside `ensure_schema_upgrades()` in `app/cli.py` using nullable columns or explicit `DEFAULT` values so existing production rows never fail.
* Always test migrations against a populated PostgreSQL database in `dev` before tagging a release.

---

## 7. Recommended GitHub Repository Settings

1. **Settings -> General -> Pull Requests:** Enable **Automatically delete head branches**.
2. **Settings -> Rules -> Rulesets -> New branch ruleset** targeting the default branch (`main`):
   * **Restrict deletions**
   * **Block force pushes**
   * **Require a pull request before merging** (set *Required approvals* to `0` for solo repositories)
   * **Require status checks to pass** -> enable *Require branches to be up to date* and add **`pytest`**

---

## 8. Daily Cheat Sheet

```bash
# 1. Start work (DEV)
git switch main && git pull origin main && git switch -c feat/task-name

# 2. Compile translations, test & verify in Docker Postgres (DEV)
pybabel compile -d app/translations && pytest --cov=app
docker compose up -d --build

# 3. Push & open PR (merge on GitHub after green CI)
git add . && git commit -m "feat(scope): summary (v10.1.0)"
git push -u origin feat/task-name

# 4. Tag release (DEV)
git switch main && git pull origin main && git branch -d feat/task-name
git tag -a v10.1.0 -m "Release v10.1.0" && git push origin v10.1.0

# 5. Backup & deploy (PROD)
cd /opt/docker/family-app && mkdir -p backups
docker exec family-app-prod flask --app wsgi:app admin backup-export --output /tmp/pre.zip
docker cp family-app-prod:/tmp/pre.zip ./backups/pre_v10.1.0_$(date +%Y%m%d_%H%M).zip
docker exec family-app-prod rm -f /tmp/pre.zip
git fetch --tags && git checkout v10.1.0 && docker compose up -d --build
curl [http://127.0.0.1:5560/health](http://127.0.0.1:5560/health)
```
