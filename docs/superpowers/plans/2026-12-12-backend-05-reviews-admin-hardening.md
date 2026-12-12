# Backend Plan 5: Reviews, Admin and Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Travelers review completed trips, admins manage users, settings, reviews and the audit log, unanswered booking requests close by themselves after 48 hours, and everything deferred from Plans 1 to 4 is settled.

**Architecture:** Two new modules, `reviews` and `settings`; `users` and `audit` get admin endpoints. A small background loop inside the API process closes unanswered requests through the same booking workflow everyone else uses. One table of error codes and one table of who may call what drive the docs, the OpenAPI responses and the tests, so they cannot drift apart.

**Tech Stack:** As Plan 4, plus `prometheus-client` (runtime) and `schemathesis` (tests).

**Spec:** `docs/superpowers/specs/2026-12-11-backend-mvp-design.md` §7 (Review, PlatformSetting), §10, §11, §12, §13, §14, §15, §16, §18 items 9 to 11, §19.2. Ahmed's decision of 2026-12-12: close requests automatically after 48 hours without an answer.

## Global Constraints

- Global Constraints of Plans 1 to 4 still apply.
- **Lock order everywhere: provider, tour, tour date, booking, review.**
- `average_rating` and `review_count` count `visible` reviews only, and change in the same transaction as the review. `average_rating` is 0 without reviews.
- A review: rating 1 to 5, optional comment up to 2,000 characters, one per booking, only for the traveler's own `completed` booking. No edit or delete.
- Every admin change is audited in its own transaction.
- Admin lists return `page.total`; no other list does.

### Calls made here

- **Auto-close:** a `pending` booking older than `pending_booking_expiry_hours` (48) becomes `rejected` with a system note, and its places are released. No new status. The audit event has no actor and the reason `no_answer`. The loop runs at startup and every `BOOKING_EXPIRY_INTERVAL_SECONDS` (300; 0 turns it off). Each booking closes in its own transaction, and one that was just answered is skipped. The free host sleeps when idle, so the startup run is what catches up.
- **Settings:** `cancellation_cutoff_hours` 24 (0 to 720), `pending_booking_expiry_hours` 48 (1 to 720), `max_images_per_tour` 10 (1 to 30), `show_provider_contact_to_travelers` false. Only changed keys are stored. Changes apply to existing bookings too.
- **Provider contact:** when the setting is on, a traveler sees the provider's email and phone on their own `accepted` or `completed` bookings. Public pages never show it.
- **Suspending a user** ends their sessions. If they are an approved provider, their profile is suspended as well, with the usual cascade, because nobody could answer their bookings. A suspended traveler's pending requests are cancelled. Reactivating the user does not approve the provider profile again: an admin does that. Admins cannot change their own status, and two admins cannot suspend each other at the same moment.
- **Reviewer names** are public as first name plus initial ("Mona A.").
- **Approving a tour** accepts an optional `{"submitted_at": ...}`, the value the admin saw. If the tour was submitted again since, the answer is `409 TOUR_CHANGED`. New column `tours.submitted_at`.
- **Rate limits** are dependencies, which FastAPI runs before it validates the body. The per-email login limit needs a valid email, so login also gets 30 per minute per IP. Reset-password gets 10 per minute per IP.
- **Metrics** use `prometheus-client` directly: the request middleware already has the timing and route, so the instrumentator would add nothing. `/metrics` is open in `local` and `test`. Elsewhere it needs `Authorization: Bearer <METRICS_TOKEN>`, and is 404 without a configured token.
- **Left for Plan 6:** S3 storage, trusted proxy addresses, runbooks. **Left as a product decision:** a limit on open requests per traveler, and re-approval after a business rename.

## Review Focus

1. **A provider answers in the second the 48 hours run out:** one of the two wins, places are released at most once, and the provider gets a clear `INVALID_STATE_TRANSITION`. Task 3.
2. **Several copies of the loop, or a booking that fails to close:** nothing closes twice, and one bad booking does not stop the rest or kill the loop. Task 3.
3. **Two reviews of one tour, or a double click on "send review", at the same moment:** the rating stays exact and the second click is `409 REVIEW_ALREADY_EXISTS`. Task 2.
4. **Suspending a user while their own requests are in flight:** no pending booking stays on a suspended provider's tour, and the database never deadlocks. Task 4.
5. **Odd input on every endpoint** (huge numbers, NUL, wrong types): never a 500. Task 6.

---

## File Structure

```text
backend/app/core/error_catalog.py          code -> (status, meaning); documents(*codes) for routes
backend/app/core/metrics.py                registry per app, /metrics route
backend/app/modules/settings/{models,schemas,service,router}.py
backend/app/modules/reviews/{models,schemas,repository,service,router}.py
backend/app/modules/bookings/closing.py    close many pending bookings, one transaction each; expiry loop
backend/app/modules/users/admin.py         UserAdminService
backend/app/modules/audit/{router,schemas,repository}.py
backend/migrations/versions/0006_reviews_settings.py
backend/scripts/export_docs.py             error catalog + authorization matrix, --check
backend/scripts/access_matrix.py           who may call what
backend/tests/contract/test_fuzz.py
docs/{error-catalog,authorization-matrix,threat-model}.md, docs/adr/*.md
```

### Task 1: Platform settings

**Files:** create `modules/settings/*`, migration `0006` (all schema changes of this plan: `platform_settings`, `reviews`, `tours.submitted_at` filled from `updated_at` for tours in review, partial index on pending bookings); modify `bookings/states.py`, `bookings/workflow.py`, `bookings/service.py`, `bookings/schemas.py`, `tours/images.py`. Test: `tests/integration/test_settings.py`.

**Interfaces (produces):**
- `PlatformSettings` (frozen model with the four fields and defaults); `load_settings(session) -> PlatformSettings`.
- `GET` and `PATCH /admin/settings`; audit action `settings.updated` with `{"changes": {key: [old, new]}}`.
- `cancellation_deadline(date, cutoff_hours: int) -> datetime`; `apply_action(..., cutoff_hours: int | None = None, audit_reason: str | None = None, actor_id: UUID | None)` replaces `enforce_cutoff`.
- `BookingOut.build(booking, show_contact: bool)`; `BookingOut.provider` gains `contact_email` and `phone`.

- [ ] **Step 1: Failing tests:** defaults without any row; patch one key keeps the others; a no-op patch writes no audit row; out of range, null, unknown key, and `true` for a number → 422; cutoff 48 stops cancelling an accepted booking 36 hours ahead that 24 allows, and the message and deadline say 48; image limit 1 → second upload 409; contact is null by default, and with the setting on it shows for accepted and completed only, never in the public tour.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement. **Step 4:** Run the suite and `alembic check`; expect PASS.
- [ ] **Step 5: Commit:** `feat: add platform settings`

### Task 2: Reviews

**Files:** create `modules/reviews/*`; modify `bookings/models.py` and `schemas.py` (`BookingOut.review`), `main.py`, `models_registry.py`, `tests/factories.py` (`make_review`), `tests/conftest.py`. Tests: `tests/integration/test_reviews.py`, `tests/integration/test_review_races.py`.

**Interfaces (produces):**
- `POST /bookings/{id}/reviews` → 201; `GET /tours/{id}/reviews` (public, newest first, paginated); `GET /admin/reviews?status=&tour_id=&rating=`; `POST /admin/reviews/{id}/hide|restore`.
- `ReviewService.create(user, booking_id, data)`, `.moderate(review_id, ReviewStatus, admin, request)`.

- [ ] **Step 1: Failing tests:** a review updates the rating (5 and 4 → `"4.50"`, count 2); pending, accepted, rejected and cancelled bookings → 409 `REVIEW_NOT_ALLOWED`; foreign booking → 404; second review → 409 `REVIEW_ALREADY_EXISTS`; rating 0, 6, 4.5, `"5"` as text → 422, and so are a 2,001 character comment and NUL; hide removes it from the public list and the rating, restore brings it back, repeating either → 409; a hidden review still blocks a second one; the public list shows "Mona A." and no email, id or full name; unpublished tour → 404; the traveler's booking shows its review; sort by rating follows; 6 simultaneous reviews of one tour → exact average; 5 simultaneous sends for one booking → one review.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement: lock the tour, then check and insert, then recompute. **Step 4:** Run; expect PASS.
- [ ] **Step 5: Commit:** `feat: add reviews and review moderation`

### Task 3: Close unanswered requests

**Files:** create `bookings/closing.py`; modify `bookings/states.py` (`BookingAction.expire`), `bookings/service.py` (provider approval under lock), `core/config.py`, `main.py` (lifespan). Tests: `tests/integration/test_booking_expiry.py`, `tests/unit/test_booking_states.py`, `tests/integration/test_booking_races.py`.

**Interfaces (produces):**
- `close_pending(sessions, booking_ids, action, *, actor_id, request, audit_reason, note=None, reason=None) -> list[UUID]`
- `close_unanswered(sessions) -> list[UUID]`; `run_expiry_loop(sessions, interval_seconds)`.

- [ ] **Step 1: Failing tests:** 48 hours and a minute old → rejected, note says 48 hours, places back, audit without actor; 47 hours old → untouched; accepted and old → untouched; the setting changes the limit; two sweeps at once close each booking once; a sweep against an accept → one winner, places add up; one booking that raises does not stop the others; the loop survives a failing sweep; the app starts and stops the loop with its lifespan. A suspension that commits after the provider's request passed its first check → `PROVIDER_SUSPENDED`, booking unchanged.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement. **Step 4:** Run; expect PASS.
- [ ] **Step 5: Commit:** `feat: close booking requests nobody answered`

### Task 4: Admin users and audit log

**Files:** create `users/admin.py`, `audit/router.py`, `audit/schemas.py`, `audit/repository.py`; modify `users/router.py`, `users/schemas.py`, `providers/service.py`, `core/pagination.py` (`AdminPage[T]` with `page.total`) and every admin list. Tests: `tests/integration/test_admin_users.py`, `tests/integration/test_audit_log.py`, existing admin list tests.

**Interfaces (produces):** `GET /admin/users?role=&status=&q=`, `GET /admin/users/{id}`, `PATCH /admin/users/{id}/status` with `{"status", "reason"?}`; `GET /admin/audit-events?actor_id=&action=&entity_type=&entity_id=&created_from=&created_to=`.

- [ ] **Step 1: Failing tests:** filters, search by name or email with `%` taken literally, pages and `total` on all admin lists (total ignores the cursor, follows the filters); no password hash anywhere; suspending blocks the current access token, refresh and login; reactivating allows login; same status → 409; own status → 409 `CANNOT_CHANGE_OWN_STATUS`; suspending a provider's account takes their tours offline and closes requests; a traveler's pending requests are cancelled and accepted ones stay; two admins suspending each other at once → exactly one succeeds; audit list filters, newest first, with the actor's name and email, system events with `actor: null`, IP as text.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement. **Step 4:** Run; expect PASS.
- [ ] **Step 5: Commit:** `feat: add user management and the audit log viewer`

### Task 5: Leftovers from earlier plans

**Files:** modify `core/request_id.py`, `core/deps.py`, `core/rate_limit.py`, `core/errors.py`, `core/storage.py`, `core/pagination.py`, `tours/service.py`, `tours/images.py`, `tours/moderation.py`, `providers/service.py`, `scripts/seed.py`; create `core/metrics.py`. Tests beside the existing ones for each file, plus `tests/integration/test_metrics.py`.

- [ ] **Step 1: Failing tests, one per leftover:** the access log line has `user_id` for a signed-in request and null otherwise; invalid bodies count against the register, login and booking limits; a missing reason on `PATCH /admin/bookings/{id}` names the field `reason`, and register names `email`; a failed file write leaves no file, and an existing file intact; a slug collision retries instead of 500; approve with an outdated `submitted_at` → 409 `TOUR_CHANGED`, with the current one → 200, without one → 200; `prev_cursor` is required in the contract; a pending and a rejected provider cannot act; resubmitting records the IP; seeding locks tours and adds one review; `/metrics` counts by route template and is protected outside local.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement. **Step 4:** Run; expect PASS.
- [ ] **Step 5: Commit:** `fix: settle the follow-ups of plans 1 to 4`

### Task 6: Contract, access matrix and documents

**Files:** create `core/error_catalog.py`, `scripts/access_matrix.py`, `scripts/export_docs.py`, `tests/security/test_access_matrix.py` (replaces `test_admin_access.py` and `test_provider_access.py`), `tests/contract/test_error_catalog.py`, `tests/contract/test_fuzz.py`, the documents; modify every router (`responses=documents(...)`), `core/openapi.py`, `README.md`, `ci.yml`.

- [ ] **Step 1: Failing tests:** every code raised in `app/` is in the catalog and the other way round; every operation documents 401/403/404 where they can happen; every operation is in the matrix, and each of seven callers (anonymous, traveler, pending, suspended and approved provider, admin, suspended user) gets exactly what the matrix says; every endpoint with an owner answers 404 for someone else's object; committed documents are current; schemathesis finds no 500 and no undocumented response on any operation, with random ids and with real ones.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement, fixing what the fuzzer finds with a test of its own. **Step 4:** Run the suite, ruff, mypy, both `--check` scripts; expect PASS.
- [ ] **Step 5: Commit:** `test: prove the contract and the access rules; add security documents`

## Done when

CI is green, every Review Focus line has a passing test, and the new paths (review, hide, settings, suspend user, audit log, auto-close) work through a running server.
