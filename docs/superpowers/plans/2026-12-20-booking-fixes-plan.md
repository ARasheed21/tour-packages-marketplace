# Booking Model Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the three booking model gaps from the project audit: (B1) unanswered requests become `expired` instead of `rejected`; (B2) every tour date gets a local start time in the tour's IANA time zone, and every deadline and reminder is measured from the real start; (B3) accepted bookings complete automatically N days after the tour ends unless the provider marks a `no_show` or the traveler reports a problem. Existing data is backfilled in each phase, and the live website keeps working between phases.

**Architecture:** Statuses stay table-driven in `modules/bookings/states.py`, with two helpers (`holds_places`, `counts_as_booking`) replacing scattered checks. Times: local date + local start time + `tours.time_zone` are the truth; `tour_dates.starts_at`/`ends_at` (timestamptz) are derived by one function, `modules/tours/times.py::tour_times()`, and used by every rule and query. New work runs in the existing tick (`modules/jobs/router.py`) as batch, skip-locked, idempotent jobs. Notifications and audit follow through the existing outbox/event contract and `audit.record()`.

**Tech stack:** As before. **One new backend dependency: `tzdata`** (pure data, so Windows dev, CI and Railway agree). No new frontend dependency (`Intl` only).

**Spec:** `docs/superpowers/specs/2026-12-20-booking-model-design.md` (cited as B§n). Copy both files from `/mnt/project-files/booking-fixes/` into `docs/superpowers/{specs,plans}/` in the B1 PR.

## Global Constraints

- All earlier Global Constraints still apply (layers, error envelope, `RequestModel`, keyset pagination, UTC storage, lock order provider → tour → date → booking, no personal data in logs or audit, audit in the same transaction, events published after every check that can fail).
- Nothing time-based uses `utc_now().date()` for booking rules after B2. A grep test (`tests/unit/test_no_utc_dates.py`) fails on `.date()` comparisons inside `modules/bookings/` and `integrations/notifications.py`.
- Event contract changes are additive only; new fields are optional so old outbox rows still parse. `scripts/export_events.py` regenerates `docs/events/`.
- Postgres enum values are added inside `op.get_context().autocommit_block()`, before any update that uses them.
- Migrations that backfill run on a **copy of production data** locally (port 5433) before the PR merges, and print their counts.
- Jobs: at most 200 bookings per job per tick, one short transaction per booking, `FOR UPDATE SKIP LOCKED`. Correct whether the tick runs every 2 h or every 7 h.
- Every route change: `scripts/access_matrix.py`, `docs/openapi.json` (`scripts/export_openapi.py`), `docs/authorization-matrix.md` and `docs/error-catalog.md` (`scripts/export_docs.py`), `frontend/src/api/schema.d.ts` regenerated.
- One PR per phase (`feat/booking-b1-expired`, `feat/booking-b2-times`, `feat/booking-b3-completion`), CI green, Claude merges after Ahmed's go on a card, then **stop for Ahmed to test**. A new thread per phase.
- Work runs on Ahmed's PC through Remote Control (`C:\Ahmed\Projects\Tour Packages Marketplace`, local Postgres 17 on port 5433), or in the cloud container with apt Postgres on 5433 and a git bundle handed over through `.localdb\handover\` (as for media M2). C: is nearly full: clean `.pytest_cache` and build output when done.

## Review Focus

1. **Backfills** (Tasks B1.2, B2.2, B3.2): only no-answer rejections become expired; every tour gets a zone and every date a `starts_at`; completed bookings get `completed_at`. Down migrations restore the old state.
2. **Time math** (Task B2.1): DST gaps refused, overlaps take the first, `ends_at` for multi-day tours, zones at ±12/14.
3. **Races** (Tasks B1.3, B3.4): provider accepts or marks no-show while a job expires or completes the same booking: exactly one wins, the other gets 409 or is skipped.
4. **Holds** (Task B3.3): a held booking is never auto-completed; only admin action or completion by admin clears it.
5. **The website never decides**: deadlines and "can do X" come from API fields.

---

## File Structure

```text
backend/pyproject.toml                                  CHANGED (B2) + tzdata
backend/app/modules/bookings/states.py                  CHANGED  actions expire→expired, no_show, auto_complete, correct; holds_places, counts_as_booking; deadlines from starts_at
backend/app/modules/bookings/models.py                  CHANGED  expired, no_show, expired_reason, completed_at, completed_by, completion_held_at, completion_hold_note
backend/app/modules/bookings/workflow.py                CHANGED  time checks on starts_at; capacity/count via helpers; audit/event per target
backend/app/modules/bookings/closing.py                 CHANGED  apply_many(); close_unanswered() (no_answer + date_passed); complete_due() (B3)
backend/app/modules/bookings/events.py                  CHANGED  BookingExpired, BookingNoShow, BookingCompletionDue, BookingProblemReported; summary times
backend/app/modules/bookings/schemas.py                 CHANGED  new fields, admin union, report-problem body
backend/app/modules/bookings/service.py, router.py      CHANGED  no-show, report-problem, admin actions (B3)
backend/app/modules/bookings/repository.py              CHANGED  pending_due(), accepted_due(), filters (expired, held)
backend/app/modules/tours/times.py                      NEW (B2) tour_times(), validate_zone(), local_label()
backend/app/modules/tours/{models,schemas,service,router}.py  CHANGED (B2) zone, default start, date start_time/starts_at/ends_at, DATE_HAS_BOOKINGS
backend/app/modules/tours/browse.py                     CHANGED (B2) public dates hide started ones
backend/app/modules/settings/schemas.py                 CHANGED (B3) auto_complete_after_days
backend/app/contracts/events.py                         CHANGED  additive fields, new event data classes
backend/app/integrations/notifications.py               CHANGED  reminders on starts_at (B2), completion due + review from completed_at (B3), admin fan-out for problem reports
backend/app/notification_config/subscriptions.toml      CHANGED  rules per B§9.2
backend/app/notification_config/templates/*.en.toml     NEW/CHANGED  booking_expired(+_provider), tour_time_changed, booking_completion_due, booking_no_show, booking_problem_reported, booking_completed
backend/app/modules/notifications/render.py (or where Jinja env lives)  CHANGED (B2) local_time filter
backend/app/modules/jobs/router.py                      CHANGED  complete_bookings (B3), tour_times_refresh (B2)
backend/app/core/error_catalog.py                       CHANGED  new codes
backend/migrations/versions/0015_booking_expired.py     NEW (B1)
backend/migrations/versions/0016_tour_times.py          NEW (B2)
backend/migrations/versions/0017_booking_completion.py  NEW (B3)
backend/scripts/zone_by_country.py                      NEW (B2) prints the single-zone country map inlined in 0016
frontend/src/lib/format.ts                              CHANGED (B2) formatTourStart, timeZone option
frontend/src/features/bookings/{status.ts,BookingPage.tsx,MyBookingsPage.tsx,BookPage.tsx}  CHANGED
frontend/src/features/bookings/components/ReportProblem.tsx  NEW (B3)
frontend/src/features/provider/bookings/{status.ts,ProviderBookingPage.tsx,ProviderBookingRow.tsx}  CHANGED
frontend/src/features/provider/tours/{TourEditor.tsx,OwnDatesPage.tsx,OwnTour.tsx,schema.ts}  CHANGED (B2)
frontend/src/features/provider/tours/TimeZoneSelect.tsx NEW (B2)
frontend/src/features/tours/TourPage.tsx                CHANGED (B2) start time display
frontend/src/features/admin/bookings/{status.ts,AdminBookingPage.tsx,AdminBookingsPage.tsx}  CHANGED
frontend/src/features/admin/audit/describe.ts           CHANGED
frontend/src/features/admin/settings/SettingsPage.tsx   CHANGED (B3)
frontend/e2e/story.journey.ts                           CHANGED  journeys per phase
docs/adr/0009-booking-time-model.md                     NEW (B2)
docs/threat-model.md, docs/runbooks/deploy.md           CHANGED  hold notes / no new secrets
```

---

## Phase B1: expired status (PR `feat/booking-b1-expired`)

Small and standalone. No new settings or secrets.

### Task B1.1: states and model

- [ ] `BookingStatus.expired`; `expired_reason: Mapped[str | None]` with the two checks from B§6.2.
- [ ] `_TRANSITIONS[expire] = ({pending}, expired)`.
- [ ] Add `holds_places(status)` and `counts_as_booking(status)` to `states.py`; rewrite the capacity/count lines in `workflow.apply_action()` and `reject_pending_of_provider()` to use them. Behaviour for existing statuses must not change (existing tests stay green unchanged except the expire target).
- [ ] `apply_action(..., expired_reason=...)` sets the column when the target is expired.
- [ ] Unit tests: full action × status matrix (`tests/unit/test_booking_states.py`), helper sets.

### Task B1.2: migration 0015 with backfill

- [ ] `autocommit_block`: `ALTER TYPE booking_status ADD VALUE IF NOT EXISTS 'expired'`.
- [ ] Add `expired_reason`, then backfill per B§6.2 (audit entry `actor_id IS NULL AND action = 'booking.rejected' AND reason = 'no_answer'`, fallback on `provider_note LIKE 'The provider did not answer within %'`), then add the checks.
- [ ] Insert one `booking.expired` audit row per changed booking (reason `migration_status_backfill`, actor null) with plain SQL; the `audit_seal` job chains them on the next tick. Confirm the append-only trigger allows INSERT from the migration role.
- [ ] Downgrade: expired → rejected, drop column, rebuild the enum (rename/create/cast/drop).
- [ ] `tests/integration/test_booking_expired_migration.py`: seed both kinds of rejections, upgrade, assert only the no-answer ones moved; downgrade round trip.
- [ ] Run on a copy of production data; paste the counts in the PR body.

### Task B1.3: expiry job and event

- [ ] `closing.py`: rename `close_pending` → `apply_many` (keep a thin alias until callers move); `close_unanswered` passes `expired_reason="no_answer"` and audit reason `no_answer`.
- [ ] `contracts/events.py`: `BookingExpiredData { booking, reason: Literal["no_answer","date_passed"], traveler, provider }`, registered as `BookingExpired`. Keep `no_answer` in `RejectCause` with a comment "no longer emitted".
- [ ] `events.publish_booking_change`: expired → `BookingExpiredData`.
- [ ] `subscriptions.toml` + templates `booking_expired.en.toml` (traveler, email + in-app) and `booking_expired_provider.en.toml` (provider, in-app). Remove the no-answer branch from `booking_rejected.en.toml` only after confirming no queued events still use it (keep the branch; it's harmless).
- [ ] Tests: `test_booking_expiry.py` now expects `expired`; race test: provider accepts while `close_unanswered` runs → one of them wins (extend `test_booking_races.py`); `test_booking_notifications.py` for both recipients.

### Task B1.4: API and website

- [ ] Schemas: `expired_reason` on all booking outputs; filters accept `expired`.
- [ ] Website: `STATUSES`/`STATUS_LABEL`/`statusText` in `features/bookings/status.ts` ("No answer in time"), provider and admin `status.ts` ("Expired"), list filters, `audit/describe.ts` ("A booking request expired because nobody answered"). Remove the "Not accepted also fits…" comment.
- [ ] Regenerate `schema.d.ts`; Vitest for status maps; update `story.journey.ts` where it checks the no-answer label.

### Task B1.5: docs and finish

- [ ] Copy spec + plan into `docs/superpowers/`. Update `docs/events/README.md`, error catalog, original MVP spec §8 pointer ("see 2026-12-20 booking model design").
- [ ] PR body: what changed, backfill counts, how to test ("make a request, wait or set expiry to 1 h, run the Jobs workflow by hand, see Expired on both sides").
- [ ] **Stop.** Ahmed tests, then says go for B2 in a new thread.

---

## Phase B2: start times and time zones (PR `feat/booking-b2-times`)

### Task B2.1: time helpers

- [ ] Add `tzdata` to `pyproject.toml` (and the lock file).
- [ ] `modules/tours/times.py`:
  - `validate_zone(name) -> str` (in `zoneinfo.available_timezones()`, else 422 `INVALID_TIME_ZONE`).
  - `tour_times(date, start_time, zone, duration_days) -> (starts_at, ends_at)`: build local `datetime(fold=0)`, round-trip through UTC, refuse a gap with 422 `TIME_NOT_IN_ZONE`; `ends_at` = local midnight of `date + duration_days`.
  - `local_label(starts_at, zone) -> str` for templates.
- [ ] Unit tests per B§13 (Cairo, New York both DST days, Kiritimati, Pago Pago, gap, overlap, 1/3/14-day tours).

### Task B2.2: migration 0016 with backfill

- [ ] `scripts/zone_by_country.py` reads `zone1970.tab` from the `tzdata` package and prints `{country_code: zone}` for countries with exactly one zone; inline its output in the migration as a VALUES list (the migration must not depend on the installed tzdata version).
- [ ] Add columns nullable, backfill per B§6.1 (zone from map else `UTC`, 09:00 starts, `AT TIME ZONE` for instants), then `SET NOT NULL` on `start_time`, `starts_at`, `ends_at`; add `ix_tour_dates_starts_at`.
- [ ] Audit: one `tour.updated` row per tour, reason `migration_tour_times`.
- [ ] Log how many accepted bookings get an earlier cancellation deadline than before (expected 0).
- [ ] Check Python and Postgres agree: an integration test compares `tour_times()` with the migrated values for every seeded date.
- [ ] Downgrade drops the columns.

### Task B2.3: tours API

- [ ] Model + schemas: `time_zone`, `default_start_time` on tours; `start_time`, `starts_at`, `ends_at`, `time_zone` on dates. Add `time_zone` to `REQUIRED_FOR_REVIEW` (and the `complete_for_review` check, in 0016).
- [ ] `TourService.add_date`/`update_date` call `tour_times()`; 409 `TOUR_TIME_ZONE_MISSING` when the tour has no zone.
- [ ] Changing a tour's `time_zone`/`duration_days`, or a date's `start_time`: recompute not-started dates; provider gets 409 `DATE_HAS_BOOKINGS` if any not-started date has pending/accepted bookings. Admin path allowed and publishes `TourTimeChanged` per affected booking.
- [ ] `browse.py`: public dates where `starts_at > now` (instead of `date >= today`).
- [ ] Tests: `test_provider_tours.py`, `test_tour_dates.py`, `test_public_tours.py` extended; access matrix.

### Task B2.4: booking rules on starts_at

- [ ] `states.cancellation_deadline(starts_at, hours)`; `workflow._check_dates` compares instants: accept needs `now < starts_at`, complete needs `now ≥ starts_at` (`TOUR_NOT_STARTED`), cancel cutoff from `starts_at`.
- [ ] `create` refuses a date whose `starts_at` has passed (same error as today).
- [ ] `schemas._answer_due_at` = min(created + expiry, `starts_at`); outputs add `starts_at`, `ends_at`, `start_time`, `time_zone`.
- [ ] `close_unanswered` also expires pending with `starts_at ≤ now` (`date_passed`); repository `pending_due(now, expiry)` returns `(id, reason)`.
- [ ] `tests/unit/test_no_utc_dates.py` (grep guard). Update `test_booking_deadlines.py` with a Cairo and a New York tour.

### Task B2.5: events, reminders, templates

- [ ] `BookingSummary` + optional `starts_at`, `start_time`, `time_zone`; `TourDateApproachingData` + `starts_at`; new `TourTimeChangedData`.
- [ ] `scan_reminders`: approaching = accepted with `starts_at − 24 h ≤ now < starts_at`; review reminder unchanged until B3.
- [ ] Jinja filter `local_time`; update `booking_*`, `tour_date_approaching` templates to show the local start; new `tour_time_changed.en.toml` + rule.
- [ ] Tests: old outbox payload without the new fields still renders; reminder window at tick gaps of 2 h and 7 h.

### Task B2.6: tzdata refresh job

- [ ] Store the last seen `tzdata.IANA_VERSION` (internal row in `platform_settings`, not exposed in the admin settings API).
- [ ] `Job("tour_times_refresh")`: when the version differs, recompute `starts_at`/`ends_at` for dates that haven't started, 500 per tick, then store the new version. Returns `{"tour_times_refreshed": n}`.
- [ ] Test with a monkeypatched version string.

### Task B2.7: website

- [ ] `TimeZoneSelect.tsx` (filter box + `<select>` over `Intl.supportedValuesOf("timeZone")`, browser zone first); tour editor fields "Time zone" and "Usual start time"; Zod schema; required for submit.
- [ ] `OwnDatesPage.tsx`: `<input type="time">` per date, prefilled; list shows the time; handle `DATE_HAS_BOOKINGS` and `TIME_NOT_IN_ZONE` messages.
- [ ] Notice "Check your tour's time zone" (zone `UTC` and destination country not a UTC country).
- [ ] `lib/format.ts`: `formatTourStart(starts_at, time_zone)` and "your time" hint; use on `TourPage`, `BookPage`, `BookingPage`, `MyBookingsPage`, provider and admin booking pages.
- [ ] Vitest with a fixed zone (`TZ=America/New_York` in the test env); journey: provider sets Cairo + 10:00 → traveler sees "10:00 (Cairo time)".

### Task B2.8: docs and finish

- [ ] `docs/adr/0009-booking-time-model.md` (B§4.1/4.2 decisions). Update threat model (no change in trust boundaries; note clock and tzdata), error catalog, events docs.
- [ ] PR body with backfill counts and test steps. **Stop.** Ahmed tests, then go for B3 in a new thread.

---

## Phase B3: auto-complete and no-show (PR `feat/booking-b3-completion`)

### Task B3.1: states and settings

- [ ] Actions `no_show` (accepted → no_show), `auto_complete` (accepted → completed, system only), `correct_to_completed` (no_show → completed, admin), `correct_to_no_show` (completed → no_show, admin, refused with `REVIEW_EXISTS_FOR_BOOKING` when a review exists).
- [ ] `PlatformSettings.auto_complete_after_days` (1–30, default 3) + update schema + admin settings page field later in B3.6.
- [ ] `workflow`: set `completed_at`/`completed_by` on completed/no_show; corrections keep `completed_at`; holds block provider `complete` (`COMPLETION_HELD`); admin complete/no_show/cancel clear the hold.
- [ ] Unit matrix extended.

### Task B3.2: migration 0017 with backfill

- [ ] `autocommit_block`: `ADD VALUE 'no_show'`. Columns per B§6.2; backfill `completed_at`/`completed_by` from `booking.completed` audit entries, else `updated_at`/`provider`; then the check; partial index on accepted.
- [ ] Downgrade: no_show → accepted (with a log line of how many), drop columns, rebuild enum.
- [ ] Migration test + run on production copy.

### Task B3.3: routes

- [ ] `POST /provider/bookings/{id}/no-show` (provider owns the tour, `now ≥ starts_at`).
- [ ] `POST /bookings/{id}/report-problem` (traveler owns it; windows per B§7; sets `completion_held_at` and note; audit `booking.completion_held`; event `BookingProblemReported`; idempotent). Rate limit 5/hour per user.
- [ ] Admin PATCH union: `no_show`, `completed` (from accepted or no_show), `{"hold": false}`. Audit `booking.hold_released` / `booking.corrected`.
- [ ] Outputs: `completed_at`, `completed_by`, `auto_complete_at` (= `ends_at + N days` while accepted and not held), `completion_held`; note only for admin and the reporting traveler. Admin filter `held`.
- [ ] Error catalog, access matrix, OpenAPI.

### Task B3.4: jobs

- [ ] `closing.complete_due(sessions, now)`: accepted, not held, `ends_at + N days ≤ now`, oldest first, limit 200, `apply_many(auto_complete, actor_id=None, audit_reason="auto_complete")`. Wire as `Job("complete_bookings")` after `expire_bookings`.
- [ ] Reminders: `BookingCompletionDue` (accepted, `ends_at ≤ now`, not held, once per booking); review reminders from `completed_at` (3–30 days), only `completed`.
- [ ] Race tests: provider marks no-show while the job runs; traveler reports while the job runs (the hold wins if it commits first; otherwise the booking is completed and the report is refused with `PROBLEM_WINDOW_CLOSED`, which the website explains). Two jobs at once complete each booking once.

### Task B3.5: events and notifications

- [ ] Event data: `BookingNoShowData`, `BookingCompletionDueData`, `BookingProblemReportedData`; `BookingCompletedData.completed_by`.
- [ ] Rules and templates per B§9.2, including the admin fan-out for problem reports (reuse the announcement fan-out pattern with role = admin, in-app only).
- [ ] Tests in `test_booking_notifications.py`.

### Task B3.6: website

- [ ] Provider booking page: "Mark no-show", "Mark completed", auto-complete line, hold banner.
- [ ] Traveler booking page: `ReportProblem.tsx` dialog, held text, `no_show` status text with the report link.
- [ ] Admin booking page: hold banner with note; Complete / No-show / Release hold / Cancel; list "Needs attention" filter.
- [ ] Settings page field; `audit/describe.ts` entries; status maps (`no_show` = "No-show").
- [ ] Vitest + journey: provider marks no-show → traveler reports a problem → admin completes.

### Task B3.7: docs and finish

- [ ] Threat model: abuse of report-problem (rate limit, admin review), no-show disputes; runbook line "a booking stuck in held: Admin → Bookings → Needs attention".
- [ ] Update the status report and roadmap Claude Docs in place (Ahmed's rule) to mark finding 6 fixed.
- [ ] PR body with backfill counts and test steps. **Stop.** Ahmed tests.

---

## After B3 (not in this plan)

- Payments design (B§11) can start from here: `awaiting_payment`, `expired_reason = payment_timeout`, a separate `payment_status`, hold blocks payout.
- Staging environment (postponed by Ahmed).
