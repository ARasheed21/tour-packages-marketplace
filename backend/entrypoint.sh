#!/bin/sh
# Container start: wait for the DB, apply migrations, then serve.
# Set FORWARDED_ALLOW_IPS to the hosting proxy's address(es); never "*" (clients could spoof IPs).
set -e
python scripts/wait_for_db.py
python scripts/migrate.py
# So that a new environment starts with an admin. It never changes an existing account, and a bad
# value must not keep the API down.
if [ -n "$ADMIN_EMAIL" ] && [ -n "$ADMIN_PASSWORD" ]; then
  python scripts/create_admin.py || echo "The admin account was not created, see above." >&2
fi
# One worker, although hosts may set WEB_CONCURRENCY: some state is kept in memory. A second copy of
# the container works, see docs/runbooks/copies.md.
# No access log: it would print query strings. The API writes its own, without them.
exec uvicorn app.main:create_app --factory \
  --host 0.0.0.0 --port "${PORT:-8000}" \
  --workers 1 --no-access-log --proxy-headers
