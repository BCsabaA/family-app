#!/bin/sh
set -e

echo "Initializing database tables, schema upgrades, and initial admin account..."
flask --app wsgi:app admin init-db

echo "Starting Gunicorn server (timeout=120s)..."
exec gunicorn --bind 0.0.0.0:5000 --workers 2 --threads 4 --timeout 120 --access-logfile - --error-logfile - wsgi:app
