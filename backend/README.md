# Backend: Tour Packages Marketplace API

FastAPI + PostgreSQL, layered modular monolith. The design is in
[`docs/superpowers/specs/2026-12-11-backend-mvp-design.md`](../docs/superpowers/specs/2026-12-11-backend-mvp-design.md),
and the API contract is in [`docs/openapi.json`](../docs/openapi.json).

## Prerequisites

- Python 3.12 and [uv](https://docs.astral.sh/uv/) (`pip install uv`)
- PostgreSQL 16+ with [pgvector](https://github.com/pgvector/pgvector) 0.8 or later, reachable on `localhost:5433`, with user `tpm` / password `tpm` and the databases `tpm` and `tpm_test`
  - **With Docker:** run `docker compose up -d db` from the repo root. It creates both databases, and pgvector is in the image.
  - **Without Docker:** run a private cluster from an installed PostgreSQL (Windows example):
    ```powershell
    & "C:\Program Files\PostgreSQL\17\bin\initdb.exe" -D .localdb\pg17 -U tpm -A scram-sha-256 -E UTF8 --pwprompt
    & "C:\Program Files\PostgreSQL\17\bin\pg_ctl.exe" -D .localdb\pg17 -o "-p 5433" -l .localdb\pg.log start
    & "C:\Program Files\PostgreSQL\17\bin\psql.exe" -h localhost -p 5433 -U tpm -d postgres -c "create database tpm;" -c "create database tpm_test;"
    ```
  - **pgvector without Docker:** on Linux build tag `v0.8.1` from source, because Ubuntu 24.04's own package is 0.6 and too old. On Windows it needs Visual Studio's C++ tools. A free Neon database for development is easier: put its address in `DATABASE_URL`.

## Run locally

```bash
cd backend
cp .env.example .env                 # then set JWT_SECRET to a long random value
uv sync
uv run alembic upgrade head
ADMIN_EMAIL=admin@example.com ADMIN_PASSWORD='choose-a-password' uv run python scripts/create_admin.py
uv run python scripts/seed.py        # optional: sample categories, accounts, tours, bookings and a review
uv run uvicorn app.main:create_app --factory --reload
```

Then open http://localhost:8000/docs.

## Test and check

```bash
uv run pytest -q                              # uses tpm_test on localhost:5433 (or TEST_DATABASE_URL)
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run python scripts/export_openapi.py       # regenerate docs/openapi.json after API changes
uv run python scripts/export_docs.py          # regenerate the error catalog and the authorization matrix
```

CI runs all of these on every pull request against a fresh Postgres 16 with pgvector, then builds the Docker image.

## Layout

- `app/core/`: config, DB, errors, security, logging
- `app/gateway/`: the request pipeline (request id, client address, limits, deadlines, idempotency,
  outside calls). It imports nothing from the app; see [`docs/gateway/README.md`](../docs/gateway/README.md)
- `app/rate_policies.py`: the named rate limits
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
- Uploaded images are re-encoded to WebP. Locally they are stored in `uploads/` and served at `/media`. With `S3_BUCKET` set, they go to a public S3-compatible bucket instead.
- A provider can change the price of a live tour (`PUT /provider/tours/{tour_id}/price`) and give a date a price of its own. Only `app/modules/tours/pricing.py` decides what a date costs ([ADR 14](../docs/adr/0014-prices.md)).
- Providers of live tours get a suggested price per date, which they use or dismiss. The rules are in `app/pricing_config.py`, the arithmetic in our `pricing-engine` package ([price suggestions](../docs/pricing/README.md)).
- A provider answers yes, no or nothing about each feature in `app/tour_features.py` (hotel pickup, pets allowed). Travelers see and filter by yes only ([ADR 16](../docs/adr/0016-tour-features.md)).

## Bookings in short

- Places are reserved when a traveler sends the request, and released when it is rejected or cancelled. A row lock on the tour date makes overselling impossible, and `tests/integration/test_booking_races.py` proves it with simultaneous requests.
- Allowed status changes live in `app/modules/bookings/states.py`. `workflow.py` applies them.
- Locks are always taken in this order: provider, tour, tour date, booking, review.
- With `PAYMENTS` on, travelers pay online after the provider accepts, for providers an admin switched on. Refunds follow the cancellation policy by themselves, and admins can give more. Each provider sees what they earned and when it is ready ([payments](../docs/payments/README.md)).
- A traveler can cancel until the tour starts. What it costs comes from the tour's cancellation policy as it was when they booked ([ADR 12](../docs/adr/0012-cancellation-policies.md)): `cancellation_now` has the amount, and `POST /bookings/{booking_id}/cancel` wants it back as `confirmed_penalty`. It is recorded, not charged. The rules live in `app/modules/cancellation/terms.py`, and what they mean for a booking in `app/modules/bookings/penalty.py`.
- Admins make the policies (`/admin/cancellation-policies`), with rules that never change afterwards. A provider chooses one for each tour, also while it is live. `POST /bookings` takes the `cancellation_policy_id` the traveler saw, and refuses when the tour has another one by now.
- A provider can cancel a booking they accepted until the tour starts, with a reason: `POST /provider/bookings/{booking_id}/cancel`. It costs the traveler nothing. Admins filter by who cancelled with `GET /admin/bookings?cancelled_by=provider`.
- Send an `Idempotency-Key` header with `POST /bookings`, so a double click or a retry can't book twice.
- Suspending a provider rejects their pending bookings and cancels the accepted ones that aren't paid yet. The rest stay for an admin to resolve.
- A request nobody answers is closed after 48 hours, and its places are free again. `closing.py` checks every 5 minutes while the API runs (`BOOKING_EXPIRY_INTERVAL_SECONDS`, 0 turns it off); when hosted, the half-hourly `POST /internal/tick` does it instead.

## Reviews in short

- A traveler can review a completed booking once, with 1 to 5 stars. The public sees the reviewer as "Mona H.".
- The tour's `average_rating` and `review_count` are recalculated under the tour's lock, so they always match the visible reviews.
- Admins can hide and restore reviews. A hidden review no longer counts.

## Administration in short

- `GET` and `PATCH /admin/settings`: hours until an unanswered request closes, open requests per traveler, images per tour, and whether travelers see a provider's contact details. Changes work at once.
- `PATCH /admin/users/{user_id}/status` suspends or reactivates an account. Suspending signs the person out everywhere, closes their open requests, and takes a provider's tours offline. Reactivating a provider's account does not approve the provider again: do that separately.
- `GET /admin/audit-events` shows who did what and when, and what changed. The log is append-only, and old entries are removed: [`docs/audit`](../docs/audit/README.md).
- Admin lists have a `total`.
- When approving a tour, send the `submitted_at` you saw. If the provider has changed the tour since, you get `409 TOUR_CHANGED` instead of approving something you never read.

## Notifications in short

- Modules publish events (`app/contracts`) in the same transaction as the change. The worker turns them into notifications, following `app/notification_config`.
- `GET` and `PUT /me/notification-preferences`: people can turn off optional emails. Account and security emails cannot be turned off.
- Travelers get a reminder the day before a tour, and one to review it 3 days after. The scheduled tick looks for them, so nothing is sent locally unless you call `POST /internal/tick`.
- `POST /admin/announcements` writes to everyone, travelers or providers, inside the website only.
- Published tours are indexed for the coming sentence search, by their words and, with `SEARCH_AI=on`, by their meaning. No address uses it yet: [`docs/search`](../docs/search/README.md).
- `POST /analytics/events` takes anonymous events from the website, and booking events are counted from the outbox. The scheduled jobs turn them into daily totals and keep the history of every offer. `GET /admin/analytics/health` says whether counting works: [`docs/analytics`](../docs/analytics/README.md).
- `/admin/notifications` lists, shows, retries and sends notifications. Sending and retrying are in the audit log, without the text.
- Processed events and email addresses are removed after 30 days, and notifications after 180 (`retention.py`).

## Operations in short

- `/health` says the process runs, `/ready` says the database answers, and `/metrics` has request and notification numbers for Prometheus. When hosted, `/metrics` needs `METRICS_TOKEN`. Traces and errors can go to [Grafana](../docs/runbooks/monitoring.md).
- Deploying, rolling back and fixing problems: [`docs/runbooks`](../docs/runbooks/deploy.md).
- Every request is one JSON log line with the route, status, duration, user id and request id.
