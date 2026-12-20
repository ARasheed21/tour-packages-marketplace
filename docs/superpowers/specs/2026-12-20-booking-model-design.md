# Booking Model Fixes — Design

Date: 2026-12-20 · Status: **approved by Ahmed on 2026-12-20 with every default in §14** · Repo: `ARasheed21/tour-packages-marketplace` (main at `535f972`)

Fixes the three booking model gaps found in the whole-project audit (status report, finding 6). Staging is postponed and is not part of this work.

---

## 1. Intent and why

The booking lifecycle works, but three things in its model are wrong for a real, global marketplace:

1. **Tours have a date but no start time or time zone.** `tour_dates.date` is a plain date, and `states.cancellation_deadline()` treats it as 00:00 UTC. A Cairo tour starting 09:00 local (07:00 UTC) closes cancellations 7 hours early; a New York tour at 09:00 (14:00 UTC) closes them 14 hours early. The "tomorrow" reminder, "can accept", "can complete" and `answer_due_at` all use the same UTC date.
2. **Accepted bookings never complete on their own.** Only the provider (or an admin) can press Complete. Providers forget, and a traveler can only review a `completed` booking, so reviews never happen and the rating system starves. There is also no way to say "the traveler didn't come".
3. **Unanswered requests are saved as `rejected`.** The 48-hour sweep uses action `expire` but lands on `rejected`. The provider's record shows rejections they never made, the traveler is told "Not accepted", and the two cases can only be told apart by reading `provider_note` text or the audit log.

These matter more once payments arrive: completion will release the provider's payout, a no-show decides a refund, and "expired" will also cover "accepted but not paid in time". Getting the states right now avoids a painful migration later.

### What exists today (`main` at `535f972`)

| Part | Where | What it does |
| --- | --- | --- |
| States | `modules/bookings/states.py` | Table-driven transitions: `accept`, `reject`, `cancel`, `complete`, `expire` (pending → **rejected**). `cancellation_deadline(date, hours)` = date 00:00 UTC − hours. |
| Workflow | `modules/bookings/workflow.py` | `apply_action()`: locks tour → date → booking, checks dates against `utc_now().date()`, moves capacity and `booking_count`, writes the audit entry, publishes the event. `reject_pending_of_provider()` for suspended providers. |
| Expiry | `modules/bookings/closing.py` | `close_unanswered()` in tick job `expire_bookings`: pending older than `pending_booking_expiry_hours` (48). One short transaction per booking. |
| Model | `modules/bookings/models.py` | `booking_status` enum: pending, accepted, rejected, cancelled, completed. `cancelled_at` + check. No `completed_at`. |
| Tour dates | `modules/tours/models.py` | `tour_dates(date, capacity, reserved_capacity, status)`, unique (tour_id, date). Tours have `duration_days`, a destination with `country_code`, no time zone. |
| Output | `modules/bookings/schemas.py` | `cancellation_deadline`, `answer_due_at` (min(created + 48 h, end of the UTC date)). |
| Reminders | `integrations/notifications.py` | `TourDateApproaching` when `date == today + 1` (UTC). `ReviewReminderDue` for completed bookings 3–30 days after the date. |
| Events | `contracts/events.py` | `BookingSummary.tour_date: date`. `BookingRejectedData.cause` includes `no_answer`. |
| Reviews | `modules/reviews/service.py` | Only `completed` bookings. |
| Website | `features/bookings/status.ts`, provider/admin `status.ts`, `OwnDatesPage.tsx`, admin `audit/describe.ts`, `SettingsPage.tsx` | Five statuses; "Not accepted" for both rejected and expired; the date input only. |
| Settings | `modules/settings/schemas.py` | `cancellation_cutoff_hours` 24, `pending_booking_expiry_hours` 48 ("apply to existing bookings too"). |
| Tick | `modules/jobs/router.py` | GitHub Actions "2-hourly" job, really every 4–7 h (audit finding). Jobs must tolerate that. |

## 2. Goals, non-goals, anti-goals

**Goals**

- G1. Every tour date has a **start moment**: a local date + local start time + the tour's IANA time zone, with the derived UTC instants `starts_at` and `ends_at` stored for queries. All rules (cancel cutoff, accept, complete, no-show, expiry, reminders) use these instants. Storage stays UTC.
- G2. Accepted bookings **complete automatically** a set number of days after the tour ends, unless the provider marks a **no-show** or someone **reports a problem** first. A new `no_show` status.
- G3. Unanswered requests become **`expired`**, with an `expired_reason`, kept apart from `rejected`. Existing data is backfilled.
- G4. Notifications, audit entries, the event contract, docs and the website all follow, in the same phase as the backend change.
- G5. The model leaves clean room for payments (`awaiting_payment`, refunds, payout release) without another status rework.

**Non-goals**

- Payments themselves, refunds, payouts (§11 only shows where they fit).
- Recurring schedules, multiple departures per day, per-date time zones.
- Staging, the outside pinger for the tick (separate audit findings).
- Translating time zone names.

**Anti-goals**

- No storing local times without a zone, and no computing deadlines in the browser. The API stays the only judge; the website only displays what the API returns.
- No rewriting of past audit entries. The audit log is append-only and hash-chained (A1/A2); backfills add new entries.

## 3. Constraints

- Free hosting as today: Railway API, Neon Postgres, tick from GitHub Actions at irregular 4–7 h gaps. Jobs are batch, idempotent, skip-locked, and correct however late they run.
- Postgres enums: `ALTER TYPE ... ADD VALUE` cannot be used in the same transaction that adds it. Migrations that add a value use Alembic's `autocommit_block()` and then update rows.
- Python `zoneinfo` needs IANA data. Railway's image has system tzdata, Ahmed's Windows PC does not: add the `tzdata` package (pure data, ~500 KB) so dev, CI and prod use the same version.
- Lock order stays provider → tour → date → booking (ADR 0002).
- Ahmed's C: drive is nearly full; no new heavy dependencies. Frontend uses `Intl` only (no date library).

## 4. Options compared

### 4.1 Where the time zone lives

| Option | For | Against |
| --- | --- | --- |
| **A. On the tour (`tours.time_zone`), start time per date (default from `tours.default_start_time`)** ✅ | One place for the provider to set; a tour happens in one place; dates stay simple. | A tour that moves between zones needs two tours (rare, acceptable). |
| B. On every date | Fully flexible. | Provider sets it every time; easy to get wrong; more UI. |
| C. On the destination | Zero provider effort. | Destinations cross zones (e.g. "Egypt" is one, "USA" is six); destinations are admin data. Used only as the **backfill/default hint**. |

### 4.2 How times are stored

| Option | For | Against |
| --- | --- | --- |
| **A. Local date + local time + zone as the truth; `starts_at`/`ends_at` (timestamptz) derived and stored** ✅ | Queries and indexes on UTC instants; local wall time survives DST rule changes (recompute). | Two representations to keep in sync (one function writes both). |
| B. Only `starts_at` UTC | Simple. | A government DST change silently moves a 09:00 tour to 08:00 or 10:00. |
| C. Only local + zone, compute in SQL `AT TIME ZONE` | No sync. | Postgres's tz data can differ from Python's; no plain index; every query computes. |

### 4.3 Auto-complete

| Option | For | Against |
| --- | --- | --- |
| **A. Tick job completes accepted bookings `auto_complete_after_days` after `ends_at`, skipping held ones; provider can mark no-show, traveler can report a problem** ✅ | Reviews flow; both sides can object; becomes the payout release later. | One more setting, two new actions. |
| B. Complete at `ends_at` with no window | Simplest. | No time to object; wrong once money is involved. |
| C. Ask the traveler to confirm | Accurate. | Most never answer; back to the same problem. |

### 4.4 Expired

| Option | For | Against |
| --- | --- | --- |
| **A. New status `expired` + `expired_reason` (`no_answer`, `date_passed`; later `payment_timeout`)** ✅ | Honest reporting; clean filter; ready for payments. | Enum change, frontend labels. |
| B. Keep `rejected` + a `closed_reason` column | No enum change. | Every report and provider stat must remember to filter; the original complaint stays. |

## 5. The booking lifecycle (after all phases)

```text
                    ┌──────────── reject (provider) ─────────────► rejected
                    │
 (create) ──► pending ─── expire (system: no_answer | date_passed) ─► expired
                    │
                    ├──── cancel (traveler any time, admin) ──────► cancelled
                    │
                    └── accept (provider, before starts_at) ──► accepted
                                                                  │
          cancel (traveler until starts_at − cutoff; admin any) ──┼──► cancelled
                                                                  │
               no_show (provider from starts_at until completed;  ├──► no_show
                        admin any time after starts_at)           │
                                                                  │
   complete (provider from starts_at; admin after starts_at;      └──► completed
             system at ends_at + N days unless held)

 admin corrections: no_show → completed  ·  completed → no_show (only while no review exists)
 hold: traveler "report a problem" on accepted/no_show (until auto-complete moment, or 14 days
       after no_show) sets completion_held_at; held bookings are skipped by the job; admin resolves.
```

Transition table (replaces `_TRANSITIONS`):

| Action | From | To | Who | Time rule |
| --- | --- | --- | --- | --- |
| accept | pending | accepted | provider | now < `starts_at` |
| reject | pending | rejected | provider | — |
| expire | pending | **expired** | system | created + expiry hours ≤ now, **or** `starts_at` ≤ now |
| cancel | pending | cancelled | traveler, admin | — |
| cancel | accepted | cancelled | traveler | now ≤ `starts_at` − cutoff |
| cancel | accepted | cancelled | admin | any |
| complete | accepted | completed | provider, admin | now ≥ `starts_at`, not held (admin may complete a held one: that resolves the hold) |
| auto_complete | accepted | completed | system | now ≥ `ends_at` + N days, not held |
| no_show | accepted | **no_show** | provider, admin | now ≥ `starts_at` |
| correct | no_show ↔ completed | | admin | completed → no_show only without a review |

Places and counters, written once as functions instead of scattered `if`s:

- `holds_places(status)`: pending, accepted, completed, no_show (past dates no longer matter, but the count stays truthful). Leaving that set (rejected, expired, cancelled) releases `reserved_capacity`.
- `counts_as_booking(status)`: accepted, completed, no_show → `tours.booking_count`. Today a cancelled accepted booking decrements; same rule.

`reject_pending_of_provider()` (suspended provider) stays **rejected** with cause `provider_unavailable`: a platform decision, not a timeout (Q8).

## 6. Data model

### 6.1 Tours and dates (migration `0016_tour_times`, phase B2)

```text
tours
  + time_zone           varchar(64)  NULL      IANA name, validated against zoneinfo; added to REQUIRED_FOR_REVIEW
  + default_start_time  time         NULL      prefills new dates (website); default 09:00 in the form

tour_dates
  + start_time          time         NOT NULL  local wall time (after backfill)
  + starts_at           timestamptz  NOT NULL  derived: (date + start_time) in tours.time_zone
  + ends_at             timestamptz  NOT NULL  derived: start of local day (date + duration_days) in the zone
  + index ix_tour_dates_starts_at (starts_at)
```

- `ends_at` = midnight local at the end of the last day. A 1-day tour on 3 Jan ends 4 Jan 00:00 local; a 3-day tour on 3 Jan ends 6 Jan 00:00 local. Simple, needs no "end time" field, and is always after the real end. (Q9)
- One function `tour_times(date, start_time, zone, duration_days) -> (starts_at, ends_at)` in `modules/tours/times.py` is the only writer. Called when a date is created/updated and when the tour's zone or duration changes (recompute all its dates that have not started).
- **DST gaps** (local time that doesn't exist, e.g. 02:30 on spring-forward day): refused with 422 `TIME_NOT_IN_ZONE`. **Overlaps** (time occurs twice): the first one (`fold=0`). Checked by a round trip through UTC.
- A date can only be added once the tour has a time zone (409 `TOUR_TIME_ZONE_MISSING`).
- **Changing times with live bookings:** a provider cannot change a date's `start_time`, or the tour's `time_zone`/`duration_days`, while a date that hasn't started has pending or accepted bookings (409 `DATE_HAS_BOOKINGS`); admins can, and the affected travelers get a `TourTimeChanged` notification (Q10).
- **tzdata updates:** a tick job `tour_times_refresh` compares `tzdata.IANA_VERSION` with the value stored in `platform_settings` (internal key) and, when it changes, recomputes `starts_at`/`ends_at` for dates that haven't started, in batches of 500. Cheap insurance against a country changing its DST rules.

**Backfill** (in the migration, plain SQL):

1. `tours.time_zone`: from the destination's country when that country has exactly one zone in `zone1970.tab` shipped with `tzdata` (Egypt → `Africa/Cairo`, Jordan → `Asia/Amman`, …). A small map is generated at migration-write time and inlined into the migration file (no runtime file reading). Otherwise `UTC`; the website then shows a "Check your tour's time zone" notice on tours whose zone is `UTC` and whose destination country is not a UTC country (no extra column).
2. `tours.default_start_time` and every `tour_dates.start_time`: **09:00** (Q2).
3. `starts_at`/`ends_at`: `((date + start_time) AT TIME ZONE time_zone)` and `((date + duration_days) AT TIME ZONE time_zone)`. 09:00 never falls in a DST gap, so Postgres and Python agree.
4. One audit entry per tour: `tour.updated`, actor null, reason `migration_tour_times`, changes `{"time_zone": [null, zone]}`.

Effect on existing accepted bookings: for zones from UTC−12 to UTC+9 the cancellation deadline moves **later** (more generous to travelers), never earlier. Only zones east of UTC+9 move earlier; the migration logs how many such bookings exist (expected: zero today).

### 6.2 Booking statuses and columns

Migration `0015_booking_expired` (phase B1):

```text
booking_status  + 'expired'                   (ADD VALUE in autocommit_block)
bookings        + expired_reason  varchar(20) NULL   check: (status = 'expired') = (expired_reason IS NOT NULL)
                                                     check: expired_reason IN ('no_answer','date_passed')
index ix_bookings_pending_created_at unchanged
```

Backfill: a booking becomes `expired` / `no_answer` when it is `rejected` **and** the audit log has a `booking.rejected` entry for it with `actor_id IS NULL AND reason = 'no_answer'`. Fallback for entries removed by audit retention: `provider_note LIKE 'The provider did not answer within %'`. One new audit entry per booking: `booking.expired`, actor null, reason `migration_status_backfill`, changes `{"status": ["rejected", "expired"]}`. Capacity is already released (rejected releases too), so nothing else changes.

Downgrade: `expired` → `rejected`, drop the column, rebuild the enum (rename type, create, cast, drop old).

Migration `0017_booking_completion` (phase B3):

```text
booking_status  + 'no_show'
bookings        + completed_at         timestamptz NULL   check: (status IN ('completed','no_show')) = (completed_at IS NOT NULL)
                + completed_by         varchar(10) NULL   'provider' | 'admin' | 'system'
                + completion_held_at   timestamptz NULL
                + completion_hold_note text        NULL   the traveler's words; never copied into audit
index ix_bookings_accepted_tour_date (tour_date_id) WHERE status = 'accepted'
```

`completed_at` is the "settled" moment for both completed and no_show (the name stays `completed_at` for both; it means "closed after the tour"). Backfill for existing completed bookings: the `booking.completed` audit entry's `created_at`, else `updated_at`; `completed_by` from the entry's actor role, else `provider`.

Platform setting: `auto_complete_after_days` (int, 1–30, default **3**).

## 7. API changes

Field changes are additive; nothing existing is removed. `docs/openapi.json` and `frontend/src/api/schema.d.ts` regenerate.

**B1 (expired)**

- `BookingStatus` gains `expired`. Outputs gain `expired_reason`. List filters accept `status=expired`.

**B2 (times)**

- Tour create/update: `time_zone`, `default_start_time`. `TourOut`/public tour: `time_zone`, `default_start_time`.
- Date create/update: `start_time` (optional on create → tour's default → 09:00). `TourDateOut`: `start_time`, `starts_at`, `ends_at`, `time_zone`.
- Booking outputs: `starts_at`, `ends_at`, `start_time`, `time_zone` (from the date/tour). `cancellation_deadline` = `starts_at − cutoff`. `answer_due_at` = min(created + expiry, `starts_at`).
- Public date lists stop showing dates whose `starts_at` has passed (today: dates before today UTC).
- New errors: `INVALID_TIME_ZONE` (422), `TIME_NOT_IN_ZONE` (422), `TOUR_TIME_ZONE_MISSING` (409), `DATE_HAS_BOOKINGS` (409), `TOUR_NOT_STARTED` (409, replaces `TOUR_DATE_NOT_REACHED` for complete/no-show; the old code stays in the catalog as deprecated). `TOUR_DATE_PASSED` now means "starts_at passed".

**B3 (completion)**

- `POST /provider/bookings/{id}/no-show` (provider of the tour).
- `POST /bookings/{id}/report-problem` (traveler) body `{ "note": string ≤ 1000 }`. Allowed on `accepted` after `starts_at` until the auto-complete moment, and on `no_show` within 14 days of `completed_at`. Idempotent: a second report while held updates nothing and returns 200.
- Admin `PATCH /admin/bookings/{id}` discriminated union gains `{"status": "no_show"}`, `{"status": "completed"}` (now also from no_show), and `{"hold": false}` (release without changing status).
- Booking outputs gain `completed_at`, `completed_by`, `auto_complete_at` (when it will happen; null when held or not accepted), `completion_held` (bool; the note only for admin and the reporting traveler).
- Admin list filter `held=true`.
- New errors: `COMPLETION_HELD` (409, provider tries to complete a held booking), `PROBLEM_WINDOW_CLOSED` (409), `REVIEW_EXISTS_FOR_BOOKING` (409, admin completed → no_show).

## 8. Jobs (tick)

Order in `tick_jobs`: `expire_bookings`, **`complete_bookings`** (B3), `reminders`, `worker`, then the rest; **`tour_times_refresh`** (B2) runs last (rare, cheap when nothing changed).

- `expire_bookings` (changed in B1/B2): pending where `created_at < now − expiry` → `no_answer`; pending where `starts_at ≤ now` → `date_passed` (B2). Same per-booking transaction helper as today, generalised as `apply_many(action, ids, ...)` (renamed from `close_pending`).
- `complete_bookings` (B3): accepted, `completion_held_at IS NULL`, `ends_at + N days ≤ now`, limit 200 per tick, oldest first, one transaction each, `FOR UPDATE SKIP LOCKED`. Because ticks are 4–7 h apart, a booking completes up to ~7 h after its moment; the website says "on or soon after".
- Heads-up (B3): the `reminders` scan adds `BookingCompletionDue` for accepted bookings whose `ends_at ≤ now` (sent once per booking via dedupe key) so the provider learns "this will complete on X unless you mark a no-show".

All jobs report counts in the tick response like the existing ones.

## 9. Events, notifications, audit

### 9.1 Event contract (`app/contracts/events.py`, additive, `docs/events/*.schema.json` regenerate)

| Change | Phase |
| --- | --- |
| `BookingExpired { booking, reason: "no_answer" \| "date_passed", traveler, provider }` — new | B1 |
| `BookingRejectedData.cause`: `no_answer` stays in the Literal (documented as no longer emitted) so old outbox rows still parse | B1 |
| `BookingSummary` + `starts_at: datetime \| None`, `start_time: time \| None`, `time_zone: str \| None` (optional so old outbox rows parse) | B2 |
| `TourDateApproachingData` + `starts_at` | B2 |
| `TourTimeChanged { booking, old_starts_at, new_starts_at, traveler }` — new (admin edits only) | B2 |
| `BookingCompletedData` + `completed_by` | B3 |
| `BookingNoShow { booking, marked_by, traveler, provider }` — new | B3 |
| `BookingCompletionDue { booking, auto_complete_at, provider }` — new | B3 |
| `BookingProblemReported { booking, traveler, provider }` — new (no note text: it may hold personal data) | B3 |

### 9.2 Notification rules (`subscriptions.toml`, templates `*.en.toml`)

| Event | Recipient | Channels | Template | Phase |
| --- | --- | --- | --- | --- |
| BookingExpired | traveler | email + in-app | `booking_expired` ("The provider didn't answer in time; your places were released" / "The date has started") | B1 |
| BookingExpired | provider | in-app only | `booking_expired_provider` ("You missed a request from …") | B1 |
| TourDateApproaching | both (as today) | as today | adds "Starts Sat 3 Jan, 09:00 Cairo time" | B2 |
| TourTimeChanged | traveler | email + in-app | `tour_time_changed` | B2 |
| BookingCompletionDue | provider | in-app only | `booking_completion_due` | B3 |
| BookingNoShow | traveler | email + in-app | `booking_no_show` (with "Report a problem" link) | B3 |
| BookingProblemReported | provider | in-app | `booking_problem_reported` | B3 |
| BookingProblemReported | admins | in-app | same, admin wording (fan-out like announcements, role = admin) | B3 |
| BookingCompleted | traveler | as today | wording: "Your trip is marked complete. How was it?" for `system` | B3 |

Templates format times with a new Jinja filter `local_time(starts_at, time_zone)` → "Sat 3 Jan 2027, 09:00 (Cairo time)". Zone label: the city part of the IANA name with `_` → space; no translation table.

Reminder timing changes (B2): `TourDateApproaching` is due when `starts_at − 24 h ≤ now < starts_at` (instead of "date is tomorrow in UTC"); with 4–7 h ticks it arrives 17–24 h before the start. Review reminders (B3) count from `completed_at` (3–30 days) instead of from the date.

### 9.3 Audit entries

| Action | Actor | Reason | Changes | Phase |
| --- | --- | --- | --- | --- |
| `booking.expired` | null | `no_answer` / `date_passed` / `migration_status_backfill` | status | B1 |
| `tour.updated` | provider/admin/null | — / `migration_tour_times` | `time_zone`, `default_start_time` | B2 |
| `tour_date.updated` | provider/admin | — | `start_time`, `starts_at` | B2 |
| `booking.completed` | provider/admin/null | null / `auto_complete` | status | B3 |
| `booking.no_show` | provider/admin | — | status | B3 |
| `booking.completion_held` | traveler | `problem_reported` | `{"held": [false, true]}` (no note) | B3 |
| `booking.hold_released` | admin | — | `{"held": [true, false]}` | B3 |
| `booking.corrected` | admin | — | status (no_show ↔ completed) | B3 |

Website `admin/audit/describe.ts` gets a sentence for each.

## 10. Website

**B1:** `STATUS_LABEL.expired` = "Expired" (traveler: "No answer in time"); provider list shows "Expired — no answer" so providers see their own misses; admin filters; `statusText` case; audit descriptions; settings page unchanged.

**B2:**
- Tour editor: "Time zone" select (searchable list from `Intl.supportedValuesOf("timeZone")`, prefilled with the browser's zone for new tours, required to submit for review) and "Usual start time" (`<input type="time">`, default 09:00).
- Dates page: start time per date (prefilled with the usual start), shown in the list.
- Notice on tours with zone `UTC` whose country isn't UTC: "Check your tour's time zone."
- Public tour page and booking pages: "Starts Sat 3 Jan, 09:00 (Cairo time)", plus "That's 08:00 your time" when the viewer's zone differs. `formatMoment` gets a `timeZone` option; `lib/format.ts` gains `formatTourStart(starts_at, time_zone)`.
- Cancellation texts use the API's deadline as today; nothing computed in the browser.

**B3:**
- Provider booking page: "Mark no-show" (from start), "Mark completed" (from start); text "Completes automatically on {auto_complete_at}" with the hold state.
- Traveler booking page: "Report a problem" (when allowed) → small form; held state text; `no_show` status text with the report link.
- Admin booking page: hold banner with the traveler's note, buttons Complete / No-show / Release hold / Cancel; list filter "Needs attention" (`held=true`).
- Settings page: "Complete bookings automatically after N days".
- `STATUS_LABEL.no_show` = "No-show".

All status maps are `Record<BookingStatus, …>`, so TypeScript fails the build until every new status has a label (that's how future payment states will be caught too).

## 11. Room for payments (not built)

Expected shape when payments arrive, so nothing here blocks it:

- **New booking status `awaiting_payment`** between pending and accepted: provider accepts → `awaiting_payment`; traveler pays within X hours → `accepted` (confirmed); otherwise **`expired` with reason `payment_timeout`** — a new value in the existing `expired_reason` check, no new status. `holds_places` includes `awaiting_payment`.
- **Money state is a separate dimension**, not more booking statuses: a future `payments` module owns `payment_status` (`unpaid`, `paid`, `refund_pending`, `refunded`, `partially_refunded`) and listens to booking events. "Refunded" is never a booking status.
- **Policy hooks** that map today's outcomes to money: `cancelled` before the cutoff → full refund; after the cutoff (admin) → admin chooses; `rejected`/`expired` after payment → full refund; `no_show` → no refund by default; `completed` → payout becomes releasable; a **completion hold blocks payout release**. This is why the hold exists now.
- `completed_by = system` plus the N-day window doubles as the payout dispute window.
- Events already carry `booking_id`, `total_price`, `currency`; the payments module needs nothing new from bookings beyond B1–B3.

## 12. Delivery order (becomes the plan)

| Phase | PR | Contents | Stop |
| --- | --- | --- | --- |
| **B1** Expired status | `feat/booking-b1-expired` | enum + column + backfill (0015), state table rework (`holds_places`, `counts_as_booking`), `BookingExpired` event + 2 templates, audit, website labels, docs | Ahmed tests: a request expires, shows "Expired", old ones backfilled |
| **B2** Start times and time zones | `feat/booking-b2-times` | `tzdata`, `tours/times.py`, 0016 + backfill, API fields and rules, `date_passed` expiry, reminders on `starts_at`, `TourTimeChanged`, `tour_times_refresh` job, website editor/dates/display, ADR 0009 | Ahmed tests: set a zone and time, see deadlines in local time, reminder timing |
| **B3** Auto-complete and no-show | `feat/booking-b3-completion` | 0017, actions no_show/report/hold/correct, `complete_bookings` job, setting, 4 events + templates, review reminder from `completed_at`, website for all three roles | Ahmed tests: a past booking completes on the next tick; no-show and report flows |

B1 first because it's small, standalone and warms up the migration pattern. B3 needs B2's `ends_at`.

## 13. Testing

- **Unit:** transition table (every action × every status); `holds_places`/`counts_as_booking`; `tour_times` for Cairo, New York (DST both ways), Kiritimati (+14), Pago Pago (−11), a DST gap (refused), an overlap (fold 0), multi-day `ends_at`; deadline and `auto_complete_at` math; template filter `local_time`.
- **Integration:** each migration up/down on a copy of production data (restored locally on port 5433), checking counts: every no-answer rejection becomes expired and nothing else; every tour gets a zone; every date gets `starts_at`. Jobs: two `complete_bookings`/`expire_bookings` runs at once complete each booking once (SKIP LOCKED); a held booking is skipped; a provider accepting while expiry runs (race test like `test_booking_races.py`). API: every new route through `scripts/access_matrix.py`.
- **Event contract:** old outbox payloads (no `starts_at`) still parse; generated JSON schemas match.
- **Website:** Vitest for status maps, `formatTourStart` with a fixed zone, forms; Playwright journeys (Chrome in the container) for provider sets zone → traveler books → sees local time; provider marks no-show → traveler reports problem → admin resolves.
- **Clock:** all tests use the existing `app.core.clock` override; no real waiting.

## 14. Questions for Ahmed (each has a default)

| # | Question | Default if no answer |
| --- | --- | --- |
| Q1 | Time zone on the tour (one per tour) or on each date? | **On the tour**; start time per date |
| Q2 | Start time to give existing dates in the backfill? | **09:00 local** |
| Q3 | Zone for existing tours whose country has several zones? | **UTC**, with a "check your time zone" notice to the provider |
| Q4 | Days after the tour ends before bookings complete automatically? | **3 days** (admin setting, 1–30) |
| Q5 | Who can mark a no-show, and until when? | **Provider** from the start until it completes; **admin** any time after the start |
| Q6 | Should travelers be able to "report a problem" that pauses auto-complete? | **Yes**, admin resolves; window = until auto-complete, or 14 days after a no-show |
| Q7 | Tell the provider when one of their requests expires? | **Yes, in-app only** (traveler gets email + in-app) |
| Q8 | Requests closed because a provider was suspended: rejected or expired? | **Rejected** (cause `provider_unavailable`), as today |
| Q9 | When does a tour "end"? | **Midnight local after the last day** (date + duration_days); no end-time field |
| Q10 | Can providers change a start time or zone once people have booked? | **No** (409); admin can, and travelers are notified |
| Q11 | Expire pending requests when the tour starts, even before 48 h? | **Yes** (`date_passed`) |
| Q12 | Show the traveler's own local time next to the tour's? | **Yes**, as a hint when the zones differ |

## 15. Left to the builder

- Exact template wording (plain, like the existing ones).
- Whether `apply_many` lives in `closing.py` or a new `jobs.py` in the bookings module.
- The zone picker's UI (plain `<select>` with a filter box is enough; no new dependency).
- Index choices beyond those listed, after `EXPLAIN` on production-sized data.
- Whether the country → zone map is generated by a script committed under `scripts/` (preferred) or written by hand.
