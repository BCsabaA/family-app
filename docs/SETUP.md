# Deployment & Operations Guide (v10.0.0)

## 1. Production Deployment (Docker Compose — Standalone DB)

1. Clone the repository into a dedicated server directory (e.g. `/opt/docker/family-app`):
   ```bash
   git clone https://github.com/<your-username>/family-app.git /opt/docker/family-app
   cd /opt/docker/family-app
   cp .env.example .env
   ```
2. Generate a secure `SECRET_KEY`:
   ```bash
   python3 -c "import secrets; print(secrets.token_hex(32))"
   ```
3. Edit `.env` with production values:
   * `FLASK_ENV=production`
   * `SECRET_KEY=<generated-64-hex-string>`
   * `POSTGRES_PASSWORD=<strong-password>`
   * `INITIAL_ADMIN_USER` and `INITIAL_ADMIN_PASSWORD`
   * If serving behind HTTPS reverse proxy (Caddy / Nginx / Tailscale HTTPS): set `TRUST_PROXY=true` and `SESSION_COOKIE_SECURE=true`.
4. Build and start the standalone stack:
   ```bash
   docker compose up -d --build
   ```
5. Verify container health:
   ```bash
   docker compose ps
   curl http://localhost:${APP_PORT:-5000}/health
   ```

## 2. Migrating Data from an Existing Instance

1. In the source instance, open **Admin → Backup & Restore**, click **Full Backup**, and download the `.zip` archive.
2. In the fresh production instance, sign in with the initial admin account, open **Admin → Backup & Restore**, and upload the `.zip` for **Dry-Run Preview**.
3. Select **Replace / Restore**, tick the `core_users` confirmation box, keep **Overwrite existing files** enabled, and click **Execute Import**.
4. Sign back in with your migrated user credentials and verify photos, document scans, and Markdown notes.

## 3. Automated Scheduled Backups (Cron Example)

To create a daily full backup ZIP at `03:15` and keep the last 14 archives on the host:

```bash
# Example crontab entry (adjust host paths)
15 3 * * * docker exec family-app flask --app wsgi:app admin backup-export --output /app/instance/daily_backup.zip && mv /opt/docker/family-app/instance/daily_backup.zip /path/to/backups/family-app_$(date +\%Y-\%m-\%d).zip && find /path/to/backups -name "family-app_*.zip" -mtime +14 -delete
```

## 4. Upgrading to Future Releases

```bash
cd /opt/docker/family-app
git fetch --tags
git checkout v10.0.1
docker compose up -d --build
```
`docker-entrypoint.sh` automatically runs idempotent `flask --app wsgi:app admin init-db` schema checks on every startup.
