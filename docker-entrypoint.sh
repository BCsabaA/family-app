#!/bin/sh
set -e

echo "Initializing database tables and verifying initial admin account..."
flask --app wsgi:app admin init-db

echo "Starting Gunicorn server..."
exec gunicorn --bind 0.0.0.0:5000 --workers 3 wsgi:app
