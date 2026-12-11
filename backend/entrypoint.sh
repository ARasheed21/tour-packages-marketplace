#!/bin/sh
# Container start: wait for the DB, apply migrations, then serve.
# Set FORWARDED_ALLOW_IPS to the hosting proxy's address(es); never "*" (clients could spoof IPs).
set -e
python scripts/wait_for_db.py
alembic upgrade head
exec uvicorn app.main:create_app --factory \
  --host 0.0.0.0 --port "${PORT:-8000}" \
  --proxy-headers
