#!/bin/sh
# Apply migrations, then serve. Hosts such as Render set PORT.
set -e
alembic upgrade head
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips "*"
