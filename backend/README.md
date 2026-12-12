# Backend: Tour Packages Marketplace API

FastAPI + PostgreSQL, layered modular monolith. The design is in
[`docs/superpowers/specs/2026-12-11-backend-mvp-design.md`](../docs/superpowers/specs/2026-12-11-backend-mvp-design.md),
and the API contract is in [`docs/openapi.json`](../docs/openapi.json).

## Prerequisites

- Python 3.12 and [uv](https://docs.astral.sh/uv/) (`pip install uv`)
- PostgreSQL 16+ reachable on `localhost:5433`, with user `tpm` / password `tpm` and the databases `tpm` and `tpm_test`
  - **With Docker:** run `docker compose up -d db` from the repo root. It creates both databases.
  - **Without Docker:** run a private cluster from an installed PostgreSQL (Windows example):
    ```powershell
    & "C:\Program Files\PostgreSQL\17\bin\initdb.exe" -D .localdb\pg17 -U tpm -A scram-sha-256 -E UTF8 --pwprompt
    & "C:\Program Files\PostgreSQL\17\bin\pg_ctl.exe" -D .localdb\pg17 -o "-p 5433" -l .localdb\pg.log start
    & "C:\Program Files\PostgreSQL\17\bin\psql.exe" -h localhost -p 5433 -U tpm -d postgres -c "create database tpm;" -c "create database tpm_test;"
    ```

## Run locally

```bash
cd backend
cp .env.example .env                 # then set JWT_SECRET to a long random value
uv sync
uv run alembic upgrade head
ADMIN_EMAIL=admin@example.com ADMIN_PASSWORD='choose-a-password' uv run python scripts/create_admin.py
uv run python scripts/seed.py        # optional: sample categories, accounts, tours and bookings
uv run uvicorn app.main:create_app --factory --reload
```

Then open http://localhost:8000/docs.

## Test and check

```bash
uv run pytest -q                              # uses tpm_test on localhost:5433 (or TEST_DATABASE_URL)
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run python scripts/export_openapi.py       # regenerate docs/openapi.json after API changes
```

CI runs all of these on every pull request against a fresh Postgres 16, then builds the Docker image.

## Layout

- `app/core/`: config, DB, errors, security, rate limits, middleware, logging
- `app/modules/<feature>/`: `router.py` → `service.py` → `repository.py`, plus `models.py` and `schemas.py`
- `migrations/`: Alembic migrations, which run automatically at container start (`entrypoint.sh`)
- `scripts/`: admin creation, sample data (local only), OpenAPI export, DB wait

## Auth in short

- `POST /api/v1/auth/login` returns a 15-minute bearer access token. It also sets an `HttpOnly` refresh cookie scoped to `/api/v1/auth`.
- `POST /api/v1/auth/refresh` rotates that cookie. Reusing an old refresh token revokes the whole session family.
- Admins are never created through the API. Use `scripts/create_admin.py`.

## Tours in short

- A provider creates a draft, adds at least one image, and submits it. An admin approves or rejects it. Only published tours of approved providers are public.
- Allowed status changes live in one table: `app/modules/tours/states.py`.
- Uploaded images are re-encoded to WebP. Locally they are stored in `uploads/` and served at `/media`.

## Bookings in short

- Places are reserved when a traveler sends the request, and released when it is rejected or cancelled. A row lock on the tour date makes overselling impossible, and `tests/integration/test_booking_races.py` proves it with simultaneous requests.
- Allowed status changes live in `app/modules/bookings/states.py`. `workflow.py` applies them.
- Locks are always taken in this order: provider, tour, tour date, booking.
- Send an `Idempotency-Key` header with `POST /bookings`, so a double click or a retry can't book twice.
- Suspending a provider rejects their pending bookings. Accepted ones stay for an admin to resolve.
