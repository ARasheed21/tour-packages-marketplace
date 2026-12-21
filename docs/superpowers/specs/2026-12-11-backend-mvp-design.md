# Tour Packages Marketplace — Backend MVP Design

- Date: 2026-12-11
- Status: Approved by Ahmed on 2026-12-11
- Sources of truth: `docs/reference/Tour_Package_Marketplace_MVP.md` (product), `docs/reference/API_Development_Practical_Playbook.md` (process and quality bar)
- Scope of this doc: the backend API only. The React frontend gets its own design after the backend is built, tested and deployed.

Items marked **[call]** are decisions Claude made that Ahmed has not explicitly confirmed. Everything else is either from the MVP spec or from Ahmed's answers.

---

## 1. Intent and why

Ahmed is building a real tour-package marketplace business. It starts life as a portfolio project but must be built to production standards so it can be hardened and launched without a rewrite. "Solid, not a tutorial" is the bar: real ownership checks, real concurrency safety, real migrations, tests that prove the rules, and a deployable artifact.

The backend comes first and publishes an OpenAPI contract that the React app will later consume as-is.

## 2. Goals, non-goals, anti-goals

**Goals**
- Everything in the MVP spec §14 "Definition of done" that is backend-side.
- Three roles: traveler, provider, admin. Backend-enforced authorization on every object.
- Booking capacity can never be oversold, including under concurrent requests (proven by a test).
- One consistent error envelope, cursor pagination, request IDs, structured logs, audit events.
- Free hosting that is easy to operate; one-command local setup.

**Non-goals (MVP)**: payments, payouts, commissions, tour guides, recurring availability, multi-currency, multi-language content, chat, real email delivery, recommendations, Redis.

**Anti-goals (failure even if it "works")**
- Tutorial shape: business rules inside route handlers, DB models returned as API responses.
- Any role seeing data it shouldn't (another traveler's booking, another provider's tours, traveler contact data before it's needed).
- Overselling a tour date.
- Secrets in the repo.

## 3. Constraints and confirmed decisions

| Topic | Decision | Source |
|---|---|---|
| Language/framework | Python 3.12, FastAPI | Ahmed |
| Repo | Monorepo `backend/` + `frontend/` (later), public GitHub repo `tour-packages-marketplace` under ARasheed21 | Ahmed |
| Architecture | Option A: layered modular monolith | Ahmed |
| Market | Global; English only for now | Ahmed |
| Currency | USD only (column kept, constrained to `USD`) | Ahmed |
| Time | All timestamps stored and returned in UTC (ISO 8601 with `Z`) | Ahmed |
| Cancellation | Traveler may cancel a `pending` booking any time, or an `accepted` booking up to 24h before the tour date | Ahmed |
| Capacity rule | Reserve capacity when the request is created; release on reject/cancel | MVP spec (recommended rule) |
| Hosting | Railway free plan (Docker) + Neon free Postgres and object storage + GitHub Actions CI. Render was the first choice, but it needs a credit card | Claude, accepted by Ahmed |
| Auth | Self-built JWT access tokens + rotating refresh tokens | Option A |

## 4. Approaches considered

- **A. Layered modular monolith (chosen).** Per-feature modules, each with routes, schemas (DTOs), service (business rules), repository (DB access), models. SQLAlchemy 2 async + Alembic. Own auth. More code up front; clean boundaries, testable rules, easy to grow into production.
- **B. Thin SQLModel app.** Routes query the DB, one class is both table and response. Faster, but leaks fields and scatters rules. Rejected: it is the tutorial shape Ahmed ruled out.
- **C. A + external auth provider (Auth0/Clerk/Supabase Auth).** Less auth code, but adds a vendor that is paid at scale and fits our provider-approval and suspension states poorly. Rejected for MVP.
- Microservices were not considered seriously: no stated problem they solve at this scale (Playbook §E).

## 5. Tech stack

| Concern | Choice |
|---|---|
| Runtime | Python 3.12 |
| Package/env manager | `uv` (lockfile committed) **[call]** |
| Web | FastAPI, Uvicorn |
| Validation/DTOs | Pydantic v2, `pydantic-settings` for config |
| DB | PostgreSQL 16 (Neon in prod, Docker locally), `pg_trgm` extension |
| ORM/migrations | SQLAlchemy 2.0 async + asyncpg, Alembic |
| Password hashing | Argon2id via `pwdlib` |
| Tokens | PyJWT (HS256, secret from env) |
| Rate limiting | `slowapi`, in-memory store (single instance; swap to Redis when scaling) **[call]** |
| Logging | `structlog` JSON logs |
| Metrics | `prometheus-fastapi-instrumentator` at `/metrics` **[call]** |
| Images | Pillow (verify + re-encode, strips EXIF), storage interface with Local and S3-compatible implementations |
| Tests | pytest, pytest-asyncio, httpx `AsyncClient`, real Postgres, `schemathesis` for contract fuzzing **[call]** |
| Quality | ruff (lint + format), mypy (strict on `app/`) |
| Container | Multi-stage Dockerfile, non-root user |

## 6. Repository layout

```text
tour-packages-marketplace/
├── backend/
│   ├── app/
│   │   ├── main.py                # app factory, middleware, routers
│   │   ├── core/                  # config, db session, security, errors, pagination, logging, rate limits, storage
│   │   └── modules/
│   │       ├── auth/              # register, login, refresh, logout, password reset
│   │       ├── users/             # /me, admin user management
│   │       ├── providers/         # provider profile, approval
│   │       ├── catalog/           # categories, destinations
│   │       ├── tours/             # tours, tour dates, images, public browsing, moderation
│   │       ├── bookings/
│   │       ├── reviews/
│   │       ├── audit/
│   │       └── settings/          # platform settings
│   │         (each: router.py, schemas.py, service.py, repository.py, models.py, policies.py)
│   ├── migrations/                # Alembic
│   ├── scripts/                   # seed.py, create_admin.py
│   ├── tests/                     # unit/, integration/, contract/, security/
│   ├── pyproject.toml, uv.lock, Dockerfile, .env.example
├── frontend/                      # later phase
├── docs/
│   ├── reference/                 # Ahmed's two source docs
│   ├── superpowers/specs/, superpowers/plans/
│   ├── adr/                       # one ADR per major decision
│   ├── openapi.json               # exported from the app, checked in CI
│   └── runbooks/
├── docker-compose.yml             # postgres + api for local dev
└── .github/workflows/ci.yml
```

Rules: routers are thin (parse, call service, map to DTO). Services hold rules and own the transaction. Repositories hold SQL. Policies hold "who can do what to which object". Models never leave the service layer; responses are always DTOs.

## 7. Domain model

Spec §5 entities, with these changes:

- **User**: `id (UUID)`, `name`, `email` (unique, case-insensitive), `password_hash`, `role` (traveler|provider|admin), `status` (active|suspended), `phone`, timestamps.
- **ProviderProfile**: as spec; `approval_status` pending|approved|rejected|suspended; plus `rejection_reason`, `contact_email`.
- **Category / Destination**: as spec; `status` active|inactive; destination `country_code` (ISO 3166-1 alpha-2) **[call]**.
- **Tour**: as spec, plus `rejection_reason`, `is_featured`, denormalized `average_rating`, `review_count`, `booking_count` (popularity), `published_at`. `duration_days` (integer ≥ 1) **[call]** (spec says "duration" without a unit). `included_items` / `excluded_items` as text arrays. `currency` constrained to `USD`.
- **TourImage**: as spec, plus `storage_key`. Max 10 per tour **[call]**.
- **TourDate**: `date` (calendar date, UTC), `capacity`, `reserved_capacity`, `status` open|closed. `available_capacity` is computed (`capacity - reserved_capacity`) in the DTO, not stored, so it can't drift **[call]**. DB check: `0 <= reserved_capacity <= capacity`. Unique `(tour_id, date)`.
- **Booking**: as spec, plus `contact_name`, `contact_email`, `contact_phone`, `unit_price` (price snapshot), `cancelled_at`, `cancellation_reason`, `idempotency_key` (unique per traveler).
- **Review**: as spec; `status` visible|hidden; unique `booking_id`.
- **AuditEvent**: as spec; `metadata` JSONB; `request_id`.
- **New: RefreshToken**: `id`, `user_id`, `token_hash`, `family_id`, `expires_at`, `revoked_at`, `replaced_by_id`.
- **New: PasswordResetToken**: `id`, `user_id`, `token_hash`, `expires_at` (30 min), `used_at`.
- **New: PlatformSetting**: key/value JSONB for known keys only: `cancellation_cutoff_hours` (24), `show_provider_contact_to_travelers` (false), `max_images_per_tour` (10) **[call]**.

All IDs are UUIDv7 **[call]** (time-ordered, good for keyset pagination and not guessable like integers). All timestamps are `timestamptz`.

## 8. State machines

### Provider approval
```text
pending --approve(admin)--> approved
pending --reject(admin, reason)--> rejected
rejected --reapply(provider edits profile + resubmit)--> pending      [call]
approved --suspend(admin)--> suspended
suspended --approve(admin)--> approved                                  [call: reinstate via approve]
```
Only `approved` providers can create, edit or submit tours, or act on bookings. Suspending a provider also unpublishes their published tours (moved to `unpublished`) **[call]**.

### Tour
```text
draft ----submit----> pending_review
rejected --submit--> pending_review
unpublished --submit--> pending_review          (re-review required)  [call]
pending_review --approve(admin)--> published
pending_review --reject(admin, reason)--> rejected
published --unpublish(provider)--> unpublished
published|unpublished --hide(admin)--> hidden                         [call: new state]
hidden --restore(admin)--> unpublished                                [call]
any except archived --archive(admin)--> archived (terminal)
draft --delete(provider)--> (hard delete; only drafts)
```
- **Conflict found in the spec:** it lists an admin "hide" action but no `hidden` state. Resolution **[call]**: add `hidden`, which only an admin can reverse, so a provider can't undo a moderation decision by resubmitting.
- Editable by provider only in `draft`, `rejected`, `unpublished`. To change a published tour, unpublish → edit → resubmit. Tour dates (add/close/capacity) can be managed on published tours without re-review.
- Submit requires: all required fields, active category and destination, at least 1 image **[call]**.

### Booking

> **Updated 2026-12-20:** the booking model is being reworked in three phases. See
> [2026-12-20 booking model design](2026-12-20-booking-model-design.md). Phase B1 is live:
> requests nobody answers in time become `expired` (with `expired_reason`), not `rejected`.
> Phase B2 is built: every tour has a time zone and every date a start time, and "before the
> tour" and "on/after the tour date" below mean before or after `starts_at`, the start on the
> tour's own clock ([ADR 9](../../adr/0009-booking-time-model.md)). "Times in UTC" now holds
> for stored instants only. Phase B3 is built: `no_show`, automatic completion some days after
> the tour ends (`auto_complete_after_days`), and the traveler's problem report that holds a
> booking for an admin (see the booking model design §5).

```text
pending --accept(provider)--> accepted
pending --reject(provider, note)--> rejected          (release capacity)
pending --cancel(traveler)--> cancelled               (release capacity)
pending --expire(system, no answer in time)--> expired  (release capacity; since B1)
accepted --cancel(traveler, >= 24h before start)--> cancelled   (release)
accepted --complete(provider, once the tour has started)--> completed
admin: may cancel any pending/accepted booking with a reason (release); audited
```
- "24h before the tour date" = before `date 00:00 UTC − 24h`, since tour dates have no start time in the MVP **[call]**.
- Every other transition → `409 INVALID_STATE_TRANSITION`.

## 9. Booking concurrency (the core correctness rule)

In one DB transaction:
1. `SELECT ... FROM tour_dates WHERE id = :id FOR UPDATE` (row lock).
2. Check that the tour is `published`, the date is `open` and today or later (UTC), `number_of_travelers` ≥ 1 and ≤ `max_group_size`, and that it fits within `capacity − reserved_capacity`.
3. `UPDATE tour_dates SET reserved_capacity = reserved_capacity + n`.
4. Insert the booking with `total_price = unit_price × n`.
5. Commit. The CHECK constraint is the last line of defence.

Release on reject/cancel uses the same lock. Provider capacity edits cannot go below `reserved_capacity`.

`POST /bookings` accepts an optional `Idempotency-Key` header. Repeating it returns the original booking instead of a second reservation **[call]**.

Test: N concurrent requests for the last seats on separate connections; exactly the right number succeed, the rest get `409 INSUFFICIENT_CAPACITY`, and `reserved_capacity` equals the sum of the successful bookings.

## 10. Authentication and authorization

- **Register:** `POST /auth/register` with `account_type: traveler|provider`. Provider registration also needs `business_name` (+ optional profile fields), and creates a `pending` ProviderProfile. Admins are never created through the API; they come from `scripts/create_admin.py` using env vars.
- **Login** returns a 15-minute access JWT (claims `sub`, `role`, `type=access`, `iat`, `exp`, `jti`) in the body. A 30-day refresh token goes in an `HttpOnly; Secure; SameSite` cookie scoped to `/api/v1/auth` **[call]**: safer for the React SPA than localStorage. SameSite is configurable because the frontend and API may live on different domains.
- **Refresh** rotates: the old token is revoked and a new one is issued in the same family. Reusing a revoked token revokes the whole family (stolen-token detection).
- **Logout** revokes the current family.
- **Every request** loads the user. A `suspended` user gets `403 ACCOUNT_SUSPENDED`, and suspending a user revokes all their refresh tokens.
- **Forgot password** always returns `202` (doesn't reveal whether the email exists). It creates a hashed reset token and "sends" it through an `EmailSender` interface whose MVP implementation logs a masked message. `POST /auth/reset-password` is added to complete the flow **[call]**.
- **Authorization** goes through per-module policy functions plus FastAPI dependencies (`require_role`, `require_approved_provider`). Object access is checked in services. A foreign object returns `404` (not `403`) so its existence isn't revealed **[call]**.
- **Field exposure:**
  - A provider sees a booking's contact name always, but email and phone only once the booking is `accepted` **[call]**.
  - Travelers never see provider contact unless `show_provider_contact_to_travelers` is on.
  - Public endpoints never return provider user emails.

A full authorization matrix (every endpoint × role × ownership) is generated as `docs/authorization-matrix.md` and mirrored by a parametrized test.

## 11. API contract

All spec §6 endpoints under `/api/v1`, plus these additions **[call]**:

```text
POST /api/v1/auth/reset-password
POST /api/v1/provider/tours/{tour_id}/images            (multipart)
DELETE /api/v1/provider/tours/{tour_id}/images/{image_id}
PATCH /api/v1/provider/tours/{tour_id}/images/order
POST /api/v1/provider/profile/resubmit
POST /api/v1/admin/tours/{tour_id}/restore
POST /api/v1/admin/tours/{tour_id}/feature
POST /api/v1/admin/tours/{tour_id}/unfeature
GET  /api/v1/admin/settings
PATCH /api/v1/admin/settings
GET  /health   GET /ready   GET /metrics
```

- **Public listing** (`GET /tours`): `q` (ILIKE over title and destination name, backed by trigram indexes), `destination` (slug), `category` (slug), `min_price`, `max_price`, `min_duration`, `max_duration`, `min_rating`, `featured`, `sort=newest|price_asc|price_desc|rating|popularity`, `limit` (default 20, max 100), `cursor`.
- **Pagination:** keyset cursor, an opaque base64 of `(sort_value, id)`. The response is `{ "items": [...], "page": { "limit": 20, "next_cursor": "...", "prev_cursor": null } }`. Total counts are omitted except in admin lists.
- **Status codes:** `201` create, `204` delete, `202` forgot-password; errors per the spec.
- **OpenAPI:** generated by FastAPI, every route has an explicit response model and documented error responses. Exported to `docs/openapi.json`, and CI fails if it's stale.

## 12. Errors

Every error uses the spec envelope `{"error": {"code", "message", "details", "request_id"}}`. Handlers wrap FastAPI validation (`422 VALIDATION_ERROR` with a per-field `details` list), domain exceptions, `HTTPException`, rate limiting (`429 RATE_LIMITED`) and unhandled errors (`500 INTERNAL_ERROR`, no stack traces leaked).

Initial error catalog (`docs/error-catalog.md`):
- `VALIDATION_ERROR`, `UNAUTHENTICATED`, `TOKEN_EXPIRED`, `INVALID_CREDENTIALS`
- `ACCOUNT_SUSPENDED`, `FORBIDDEN`, `PROVIDER_NOT_APPROVED`, `NOT_FOUND`
- `EMAIL_ALREADY_REGISTERED`, `INVALID_STATE_TRANSITION`, `INSUFFICIENT_CAPACITY`, `TOUR_DATE_UNAVAILABLE`
- `CANCELLATION_WINDOW_CLOSED`, `REVIEW_NOT_ALLOWED`, `REVIEW_ALREADY_EXISTS`, `TOUR_INCOMPLETE`
- `CAPACITY_BELOW_RESERVED`, `UNSUPPORTED_MEDIA_TYPE`, `PAYLOAD_TOO_LARGE`, `IDEMPOTENCY_CONFLICT`
- `RATE_LIMITED`, `INTERNAL_ERROR`

Codes are stable, so the frontend can translate messages later (globalization).

## 13. Security controls

- **Passwords:** Argon2id; minimum 8 characters and a max length.
- **JWT:** secret ≥ 32 bytes from env; algorithm pinned; `exp` and `type` validated.
- **Rate limits:**
  - login 5/min per IP+email, register 5/min per IP, forgot-password 3/min per IP
  - refresh 30/min per IP, booking create 10/min per user
- **Payload limits:** JSON bodies 1 MB; images 5 MB.
- **Images:** JPEG/PNG/WebP checked by content (not extension), re-encoded with Pillow, random storage keys.
- **CORS:** allowlist from env.
- **Headers:** security headers middleware.
- **Logs:** never log bodies, passwords, tokens or full emails (masked `a***@domain`).
- **Secrets:** env vars only; `.env.example` is committed, `.env` is gitignored.
- **Audit events:** provider approve/reject/suspend, tour approve/reject/hide/restore/archive/feature, every booking status change, user suspend/reactivate, review hide/restore, category/destination/settings edits. Each is written in the same transaction as the change.
- A short threat model (`docs/threat-model.md`) walks the Playbook §G questions per module.

## 14. Observability

- **Request ID:** a middleware accepts or creates `X-Request-ID`, echoes it in the response, binds it to logs, and includes it in errors and audit events.
- **Access log:** one structured log line per request with method, route template, status, latency, user ID and request ID.
- **Metrics:** Prometheus `/metrics` with request counts and latency histograms.
- **Health checks:** `/health` (process up) and `/ready` (DB reachable).
- **Monitoring:** Railway's log viewer for now. Alerts and dashboards are a post-MVP step and documented as such in the runbook.

## 15. Testing strategy (TDD per task)

- **Real Postgres everywhere.** Locally it's the docker-compose service; in CI it's a GitHub Actions service container. No SQLite, because locks and constraints must behave like production. Each test runs inside a transaction that's rolled back. The concurrency tests use real separate connections.
- **Unit:** state machines, policies, pricing, cursor encode/decode, validation.
- **Integration:** every endpoint's happy path and documented failures.
- **Security:**
  - the authorization matrix (each role × own/foreign object × endpoint)
  - expired, malformed and wrong-type tokens
  - refresh token reuse
  - suspended accounts
  - mass-assignment attempts (`role`, `status`, `provider_id` in bodies are ignored or rejected)
- **Concurrency:** the overselling test from §9.
- **Contract:** schemathesis against the generated OpenAPI, plus a CI check that `docs/openapi.json` is current.
- **Coverage target:** ≥ 90% on `app/modules/*/service.py` and `policies.py` **[call]**.

## 16. Local development

- `docker compose up` starts Postgres and the API with hot reload.
- `uv run alembic upgrade head` applies migrations.
- `uv run python scripts/seed.py` loads sample data: categories, destinations, 2 providers (one approved, one pending), about 10 tours in mixed states, dates, a traveler, bookings and reviews.
- `scripts/create_admin.py` creates the admin.
- The README documents all of it.

## 17. Deployment and rollback

- **One hosted environment now, called `staging`** **[call]**: a Railway free service built from the Dockerfile, plus a Neon free Postgres project. It's promoted to "production" when the business launches; a second environment can be added later as a second Railway service + Neon branch.
- **CI** (GitHub Actions on PRs and pushes to `main`): ruff, mypy, pytest against Postgres, the OpenAPI freshness check, then a Docker build. Railway auto-deploys `main` only after the CI checks pass.
- **Migrations:** run `alembic upgrade head` at container start, before Uvicorn starts. Migrations must be backward compatible (expand, then contract) so a rollback to the previous image still works.
- **Rollback:** use Railway's rollback. For data, use Neon point-in-time restore within the free plan's window. Steps go in `docs/runbooks/rollback.md`.
- **Image storage in production:** an S3-compatible bucket. Which provider is decided at deploy time; the code doesn't care. Until a bucket is configured, hosted uploads go to local disk, which is ephemeral on the free plan. That's acceptable for staging only, and it's documented.
- **Free-tier caveats** (documented):
  - the API sleeps after ~15 min idle, and the first request takes ~1 min
  - Neon free gives 1 GB of storage

## 18. Delivery order (becomes the implementation plan)

1. Repo bootstrap: uv project, ruff/mypy, docker-compose, settings, app factory, health checks, request ID, logging, error envelope, CI.
2. DB foundation: SQLAlchemy base, Alembic, UUIDv7, test DB fixtures.
3. Auth: users, register (traveler/provider), login, refresh rotation, logout, `/me`, forgot/reset, suspension check, rate limits.
4. Catalog: categories and destinations (admin CRUD + public lists).
5. Providers: profile, admin approve/reject/suspend, resubmit, audit.
6. Tours: provider CRUD, images, dates, the submit/moderation state machine, admin actions, featuring.
7. Public browsing: search, filters, sorts, keyset pagination, detail, dates, reviews list.
8. Bookings: create with locking + idempotency, traveler list/detail/cancel, provider accept/reject/complete, admin list/patch.
9. Reviews: create, denormalized rating, admin hide/restore.
10. Admin users, audit log viewer, platform settings.
11. Contract tests, authorization-matrix test, threat model, error catalog, runbooks, seed data.
12. Deploy: Railway and Neon setup, first deploy, smoke test, rollback rehearsal.

## 19. Clarifications from the builder review

1. **Endpoint list and entity fields.** `docs/reference/Tour_Package_Marketplace_MVP.md` §5–§6 is authoritative. §7 and §11 of this doc list only the changes to it.
2. **Reviews** (spec §4.6). Only the booking's traveler may review, only when the booking is `completed`, and only once per booking (DB unique constraint). Ratings are 1–5 with an optional comment, up to 2,000 characters. Reviews can't be edited or deleted by travelers in the MVP **[call]**. `average_rating` and `review_count` count `visible` reviews only. They are recalculated in the same transaction on create, hide and restore. `average_rating` defaults to 0 and is never null.
3. **Popularity.** `booking_count` = bookings currently `accepted` or `completed`. It goes up by 1 on accept and down by 1 when an accepted booking is cancelled **[call]**.
4. **Provider suspension cascade [call].**
   - Published tours become `unpublished`.
   - Pending bookings on their tours are auto-rejected with a system note, which releases their capacity.
   - Accepted bookings stay, and the admin resolves them: `PATCH /admin/bookings/{id}` can cancel them, or complete them on or after the tour date.
   - The suspended provider can log in and see their data, but can't act on anything.
5. **Pagination.** Forward-only in the MVP, so `prev_cursor` is always `null` but kept in the shape for later. Ties are broken by `id`. Sort columns are non-null, so nulls are never a problem.
6. **Published tours.** Only dates can change: add a date, close it, or change capacity (never below reserved). Tour fields, including price and `max_group_size`, are locked while published. `max_group_size` applies only to new bookings.
7. **Dates and the clock.**
   - "Today" means the current UTC date.
   - Public `GET /tours/{id}/dates` lists only `open` dates from today onward.
   - Completion is manual, by the provider or admin. There's no scheduled job in the MVP, so accepted bookings past their date stay `accepted` until someone completes them.
   - The provider bookings list supports `status` and `date_from`/`date_to` filters to find bookings that need completing.
8. **Cookies and CORS in staging.**
   - Defaults: `SameSite=Lax`, `Secure` on, CORS allowlist `http://localhost:5173`.
   - Cross-site cookie settings get finalized and tested in the frontend phase, once the frontend domain is known.
9. **Neon cold start.**
   - The container start script retries the DB connection with backoff for up to 60s, then runs `alembic upgrade head`, then starts Uvicorn.
   - `/ready` checks the DB with a 2s timeout.
   - Railway's health check points at `/health`, not `/ready`, so a sleeping DB doesn't fail deploys.
10. **Image storage.** Both implementations are in scope for the build: local, and S3-compatible via boto3, tested with `moto`. Creating a real bucket happens at deploy time (§17).

## 20. Left to the builder

- Exact Pydantic field constraints (string lengths and so on) within the rules above.
- Index choices beyond the ones named (trigram on title and destination name; status+published_at; tour_id+date).
- Internal helper structure inside each module.
- Choice of S3-compatible provider at deploy time.
