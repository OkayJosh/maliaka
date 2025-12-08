#!/usr/bin/env sh
set -e

# Apply database migrations before running the main command so workers and schedulers
# always see the latest schema (e.g., fields like due_at).
python manage.py migrate --noinput

exec "$@"
