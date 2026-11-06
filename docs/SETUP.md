# Setup & Deployment Guide

## 1. Deploying with Docker Compose (Standalone PostgreSQL)
The easiest way to run `family-app` (both for home server use and GitHub forks) is using the bundled `standalone` PostgreSQL profile:

```bash
cp .env.example .env
# Edit .env to set SECRET_KEY, INITIAL_ADMIN_PASSWORD, and APP_PORT
docker compose --profile standalone up -d --build
```

On startup, `docker-entrypoint.sh` automatically runs `flask --app wsgi:app admin init-db`, which:
1. Creates all required database tables if they do not exist.
2. Creates the initial administrator account if `core_users` is empty.
3. Seeds the default core applications (`Admin & Settings` and `Documentation`).

## 2. Connecting to an Existing External PostgreSQL Server
If you already run PostgreSQL on your host machine:
1. Create a database (e.g., `CREATE DATABASE family_app;`).
2. Set `DATABASE_URL` in `.env` to point to your server.
3. Start the application container without the standalone profile:
   ```bash
   docker compose up -d --build
   ```

## 3. Flask CLI Administration Commands
You can manage users directly from the terminal or inside the running container:

```bash
# Inside Docker container:
docker exec -it family-app flask --app wsgi:app admin create-user \
  --username alice \
  --password SecretPass123 \
  --display-name "Alice" \
  --no-admin
```

## 4. Running the Automated Test Suite
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pytest
```
