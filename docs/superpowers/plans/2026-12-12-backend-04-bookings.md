# Backend Plan 4: Bookings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Travelers request places on a tour date, providers accept, reject or complete those requests, admins manage all of them, and a date can never be oversold.

**Architecture:** One new module, `bookings`, layered like the others. Places are reserved when the request is created and released on reject or cancel. Every status change goes through one transition table and one function that holds the tour, date and booking row locks, so all roles share the same rules.

**Tech Stack:** As Plan 3. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-11-backend-mvp-design.md` §7 (Booking), §8 (booking states), §9 (concurrency), §10 (field exposure), §13 (rate limit, audit), §19.3, §19.4, §19.6, §19.7. Endpoints and fields: `docs/reference/Tour_Package_Marketplace_MVP.md` §4.5, §5, §6.

## Global Constraints

- Global Constraints of Plans 1 to 3 still apply.
- **Lock order everywhere: provider, tour, tour date, booking.** No code path may take them in another order.
- `reserved_capacity` of a date always equals the travelers in its `pending`, `accepted` and `completed` bookings.
- Transitions are exactly those in spec §8. Anything else is `409 INVALID_STATE_TRANSITION`. Each is audited in the same transaction, and audit metadata never holds contact details.
- Only a traveler can book, only for themselves. A foreign booking is `404 NOT_FOUND`.
- `total_price = unit_price × number_of_travelers`, always USD, from the price at booking time.
- Cancellation: `pending` any time; `accepted` until 24 hours before 00:00 UTC of the tour date.
- A provider always sees the contact name, and sees email and phone only while the booking is `accepted` or `completed`. Travelers never see provider contact details.
- Creating bookings: 10 per minute per user.

### Calls made here

- The request body is `tour_id`, `tour_date_id`, `number_of_travelers`, `contact_name`, `contact_email`, optional `contact_phone`, optional `traveler_note`. A tour that isn't public, or a date of another tour, is 404. A closed or past date is `409 TOUR_DATE_UNAVAILABLE`. More than `max_group_size` is `422 GROUP_TOO_LARGE`. Not enough places is `409 INSUFFICIENT_CAPACITY` with `{requested, available}`.
- `Idempotency-Key` (1 to 255 visible ASCII characters, per traveler): the same key and body returns the original booking with 201, even if the date has since filled up; the same key with a different body is `409 IDEMPOTENCY_CONFLICT`.
- Rejecting needs a note. Accepting takes an optional note. Cancelling takes an optional reason for travelers and a required one for admins.
- A pending request whose date has passed can't be accepted (`409 TOUR_DATE_PASSED`): the traveler could no longer cancel it. It can still be rejected or cancelled.
- Completing before the tour date is `409 TOUR_DATE_NOT_REACHED`.
- `PATCH /admin/bookings/{id}` takes `{"status": "cancelled", "reason": "..."}` or `{"status": "completed"}`. Admins are not bound by the 24-hour rule.
- Hiding, unpublishing or archiving a tour doesn't touch its bookings; only suspending the provider does (spec §19.4).
- The 24 hours are a constant here. Plan 5 moves them to platform settings.
- Added endpoint: `GET /admin/bookings/{id}`.

## Review Focus

1. **Overselling:** many simultaneous requests for the last places, each on its own connection. Exactly the right number succeed. Task 2.
2. **Booking while the provider is being suspended:** no pending booking may survive on a suspended provider's tour, and the places must add up. Task 4.
3. **Double clicks and retries:** the same `Idempotency-Key` sent twice at the same moment makes one booking and reserves once. Task 2.
4. **Two people acting on one booking at once** (traveler cancels while the provider accepts or rejects): places are released once, never twice, and `booking_count` stays right. Task 3.
5. **The 24-hour boundary:** exactly 24 hours before is allowed, one second later is not. Task 3.

---

## File Structure

```text
backend/app/modules/bookings/models.py      Booking, BookingStatus
backend/app/modules/bookings/schemas.py     request bodies, filters, one response DTO per role
backend/app/modules/bookings/states.py      transition table and date rules (pure functions)
backend/app/modules/bookings/repository.py  SQL
backend/app/modules/bookings/workflow.py    apply a transition with all its locks and side effects
backend/app/modules/bookings/service.py     create (locking, idempotency), reads per role, actions
backend/app/modules/bookings/router.py      traveler_router, provider_router, admin_router
backend/migrations/versions/0005_bookings.py
```

### Task 1: Create and read bookings

**Files:** create the `bookings` module and migration `0005`; modify `core/deps.py` (`TravelerUser`), `core/rate_limit.py` (`BOOKING_CREATE`), `main.py`, `models_registry.py`, `tests/conftest.py`, `tests/factories.py`. Tests: `tests/integration/test_bookings.py`, `tests/security/test_limits.py`.

**Interfaces (produces):**
- `BookingStatus`: pending, accepted, rejected, cancelled, completed.
- `BookingService.create(user, data, idempotency_key, request) -> Booking`, `.list_for_traveler(user, filters, params)`, `.get_for_traveler(user, id)`.
- `POST /bookings`, `GET /me/bookings?status=`, `GET /bookings/{id}`.
- `make_booking(session, traveler, tour, date, *, status, travelers, **fields)` factory; it also keeps `reserved_capacity` and `booking_count` right.

- [ ] **Step 1: Failing tests:** 201 `pending` with `unit_price` `"50.00"`, `total_price` `"150.00"` for 3 travelers, and `reserved_capacity` 3; a later price change leaves the booking's price alone; unpublished tour, suspended provider's tour, unknown date and another tour's date → 404 with nothing reserved; closed and past dates → 409 `TOUR_DATE_UNAVAILABLE`; today is allowed; over the group size → 422 `GROUP_TOO_LARGE`; too few places → 409 `INSUFFICIENT_CAPACITY` with details; 0 travelers, bad email, NUL, `status`, `total_price` or `traveler_id` in the body → 422; provider and admin → 403, anonymous → 401; list shows own bookings only, newest first, filterable, paginated; foreign booking → 404; no provider contact in any response; the 11th request in a minute → 429; a `booking.created` audit row without contact details.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement.
- [ ] **Step 4:** Run the suite and `alembic check`; expect PASS.
- [ ] **Step 5: Commit:** `feat: add booking requests`

### Task 2: Overselling and idempotency

**Files:** modify `bookings/service.py`. Tests: `tests/integration/test_booking_races.py`, `tests/integration/test_bookings.py`.

- [ ] **Step 1: Failing tests:** 20 simultaneous requests for 2 places each on a date with 10 → exactly 5 succeed, 15 get `INSUFFICIENT_CAPACITY`, reserved is 10; same key and body → the same booking id, reserved once, also when the date is full or the tour was unpublished meanwhile; same key, different body → 409 `IDEMPOTENCY_CONFLICT`; same key from another traveler → its own booking; 5 simultaneous requests with one key → one booking; one key used at the same moment for two different dates → one booking and one `IDEMPOTENCY_CONFLICT`; an empty or 256-character key → 422.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement. **Step 4:** Run; expect PASS. Remove the date lock and check that the overselling test fails, then restore it.
- [ ] **Step 5: Commit:** `feat: make booking creation idempotent and prove it cannot oversell`

### Task 3: Cancel, accept, reject, complete

**Files:** create `states.py`, `workflow.py`; modify `service.py`, `router.py`. Tests: `tests/unit/test_booking_states.py`, `tests/integration/test_booking_workflow.py`, `tests/integration/test_booking_races.py`.

**Interfaces (produces):**
- `BookingAction`: accept, reject, cancel, complete. `next_status(current, action)`, `cancellation_deadline(date) -> datetime`.
- `apply_action(session, booking_id, action, *, actor, request, note=None, reason=None, enforce_cutoff=False) -> None`
- `POST /bookings/{id}/cancel`; `GET /provider/bookings?status=&tour_id=&date_from=&date_to=`, `GET /provider/bookings/{id}`, `POST /provider/bookings/{id}/accept|reject|complete`.

- [ ] **Step 1: Failing tests:** every action × every status; the deadline is exactly 24 hours before midnight UTC; cancel a pending booking for tomorrow → ok; cancel an accepted one for tomorrow → 409 `CANCELLATION_WINDOW_CLOSED` with the deadline, for the day after tomorrow → ok; places and `booking_count` after each path; reject without a note → 422; accept a past date → 409; complete tomorrow's → 409, today's → ok; provider sees email and phone only when accepted or completed; foreign bookings → 404 for travelers and providers; suspended provider can read but not act; filters and pages; audit rows; simultaneous cancel and reject release the places once.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement. **Step 4:** Run; expect PASS.
- [ ] **Step 5: Commit:** `feat: add booking workflow for travelers and providers`

### Task 4: Admin and provider suspension

**Files:** modify `service.py`, `repository.py`, `router.py`, `providers/service.py`. Tests: `tests/integration/test_booking_admin.py`, `tests/integration/test_booking_races.py`.

**Interfaces (produces):** `GET /admin/bookings?status=&provider_id=&traveler_id=&tour_id=&date_from=&date_to=`, `GET` and `PATCH /admin/bookings/{id}`; `reject_pending_of_provider(session, provider_id, *, actor_id, request) -> list[UUID]`.

- [ ] **Step 1: Failing tests:** admin lists with each filter and sees full contact, traveler and provider; cancel without a reason → 422; cancel an accepted booking inside 24 hours → ok, places released; complete before the date → 409; `{"status": "accepted"}` → 422; suspending a provider rejects their pending bookings on every tour with a system note, releases places, leaves accepted ones, touches no other provider, and lists the booking ids in the audit event; booking and suspending at the same moment never leaves a pending booking.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement. **Step 4:** Run; expect PASS.
- [ ] **Step 5: Commit:** `feat: add admin booking management and suspension cascade`

### Task 5: Sample bookings and docs

**Files:** modify `scripts/seed.py`, `README.md`, `tests/integration/test_seed.py`; regenerate `docs/openapi.json`.

- [ ] **Step 1: Failing tests:** seeding adds one pending, one accepted and one completed booking for the sample traveler, with matching reserved places, also on a database seeded before this plan; a second run adds none.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement. **Step 4:** Run the suite, ruff and mypy; expect PASS.
- [ ] **Step 5: Commit:** `feat: add sample bookings`

## Done when

CI is green, the contract is regenerated, every Review Focus line has a passing test, and the whole path (book, accept, cancel, complete, suspend) works through a running server.
