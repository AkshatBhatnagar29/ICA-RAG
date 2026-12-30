#!/bin/sh
# Apply migrations, then serve. Hosts such as Render set PORT.
set -e
if ! output=$(alembic upgrade head 2>&1); then
    echo "$output"
    case "$output" in
        # A host can restart the previous release while the next one is being
        # deployed. Stopping here would take the site down until it finishes.
        *"Can't locate revision"*) echo "The database is newer than this release. Starting without migrating." ;;
        *) exit 1 ;;
    esac
fi
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips "*"
