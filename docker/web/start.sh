#!/usr/bin/env bash
set -euo pipefail

./docker/web/wait-for-it.sh "db:3306" -s -t 30 -- echo "Database is ready"

if [ "${SKIP_COLLECTSTATIC:-0}" != "1" ]; then
    python manage.py collectstatic --no-input
fi

if [ "${SKIP_MIGRATE:-0}" != "1" ]; then
    python manage.py migrate --no-input
fi

exec gunicorn "tennis.wsgi:application" --bind "0.0.0.0:8000"
