# Cancellation Policy Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (or superpowers:subagent-driven-development) to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status:** Ahmed approved the design on 2026-12-22 and asked for this plan and phase CP1 in one go. CP1 is built (differences: `docs/adr/0012-cancellation-policies.md`). Ahmed gave the go for CP2 on 2026-12-22, and it is built (differences: the same ADR). He gave the go for CP3 the same day. Its code is built (differences: the same ADR); migration 0024 follows in a second deploy.

**Goal:** Every tour has one cancellation policy, every booking keeps its own copy, and every cancellation and no-show records the penalty that follows from it. Nothing is charged until payments exist.

**Architecture:** A small module `app/modules/cancellation` owns the policy tables and the pure rules (`terms.py`: which penalty applies at a moment, how much it is, until when). A tour points at a policy; a booking stores the policy as JSON when it is made. The one place that moves bookings, `bookings/workflow.py: apply_action`, decides the penalty under the locks it already takes. The website shows what the API calculated and sends back the amount the traveler confirmed.

**Tech stack:** as before. **No new dependency.**

**Spec:** `docs/superpowers/specs/2026-12-22-cancellation-policy-design.md` (cited as C "heading"). The commented original is the Claude Doc "Cancellation policy design".

## Global Constraints

- All earlier Global Constraints still apply (layers, error envelope, `RequestModel`, UTC storage, no typed text in the audit log, additive event contract, lock order provider → tour → date → booking).
- `min_hours_before` is 0 to 2160, `penalty_percent` 0 to 100, one to five rules, always one at 0 hours, and the penalty never gets smaller as the start gets closer.
- Amount = `total_price × percent ÷ 100`, rounded half up to the cent. Hours are real elapsed hours before `starts_at`. Exactly on a limit still counts as before it. Exactly at the start is too late.
- A policy's rules never change after creation. Policies are never deleted.
- `penalty_percent` and `penalty_amount` empty means **unknown**, never zero.
- Website copy without payments, exactly: "Penalty under this policy: $200 (50%). Nothing is charged on this website."
- **Two versions run side by side for a moment** at each deploy (Railway starts the new API, which migrates, while the old one still answers; Cloudflare deploys the website on its own). So: new columns are nullable, new response fields are optional, and an old field goes only in CP3.
- Every route change: `scripts/access_matrix.py`, `docs/openapi.json`, `docs/authorization-matrix.md`, `docs/error-catalog.md`, `docs/events/`, `docs/analytics/catalog.json` and `frontend/src/api/schema.d.ts` regenerated.
- One PR per phase, CI green, merge after Ahmed's go, then **stop for Ahmed to test**.

## Review Focus

1. **A penalty the traveler never saw** (CP1.4): an old browser tab, a page left open over a limit, a request accepted while the cancel window was open. The API refuses each with the new amount.
2. **Rows the old version wrote during a deploy** (CP1.2, CP1.4): a tour without a policy or an open booking without terms still works and falls back to Flexible with 24 hours.
3. **The start moves while someone cancels** (CP1.5): both take the date's lock, so the booking is either cancelled under the old start or free under the new one.
4. **A fully free policy** (CP1.1): a platform setting of 0 hours gives one rule, 0% until the start. No division, empty table or "until 0 hours" text.
5. **Old bookings** (CP1.6): cancelled before this work, with no terms and no penalty. Pages show nothing about a penalty instead of "$0".

## File Structure

```text
backend/app/modules/cancellation/
    terms.py        NEW  Rule, CancellationTerms, FALLBACK_TERMS, percent_at, penalty_amount, applies_until, free_until
    models.py       NEW  CancellationPolicy, CancellationPolicyRule
    service.py      NEW  default_policy, policy_terms          (CP2: create, update, list)
    schemas.py      NEW  CancellationTermsOut, CancellationQuote (CP2: policy routes' bodies)
    router.py       CP2
backend/migrations/versions/0022_cancellation_policies.py   NEW (CP1)
backend/migrations/versions/0023_more_policies.py           CP2
backend/migrations/versions/0024_drop_old_cancellation.py   CP3
backend/app/modules/bookings/{models,workflow,service,schemas,events,router,repository,states}.py   CHANGED
backend/app/modules/tours/{models,repository,schemas,service,router,moderation}.py                  CHANGED
backend/app/modules/settings/schemas.py, core/error_catalog.py, contracts/events.py                 CHANGED
backend/app/modules/notifications/subscriptions.py, app/notification_config/*                       CHANGED
frontend/src/features/cancellation/{terms.ts,CancellationTerms.tsx}   NEW  words, dates and the small table
frontend/src/features/{bookings,tours,provider,admin}/*               CHANGED
docs/adr/0012-cancellation-policies.md        NEW
```

---

## Phase CP1: policy and penalty (PR `feat/cancellation-cp1-policy`)

### Task CP1.1: the rules, without a database

**Files:** create `backend/app/modules/cancellation/{__init__,terms}.py`; test `backend/tests/unit/test_cancellation_terms.py`.

**Produces:**

```python
class Rule(BaseModel): min_hours_before: int; penalty_percent: int            # frozen
class CancellationTerms(BaseModel):                                           # frozen
    policy_id: UUID | None; name: str; description: str; rules: tuple[Rule, ...]   # most hours first
FALLBACK_TERMS: CancellationTerms                                             # Flexible, 24 hours, policy_id None
def percent_at(terms, starts_at: datetime, now: datetime) -> int
def penalty_amount(total: Decimal, percent: int) -> Decimal
def applies_until(terms, starts_at: datetime, now: datetime) -> datetime | None   # None: until the start
def free_until(terms, starts_at: datetime) -> datetime | None                     # None: never free
```

- [x] Failing tests: Moderate at 7 days, 7 days − 1 s, 24 h, 24 h − 1 s and the start gives 0, 50, 50, 100, 100; `penalty_amount(Decimal("33.33"), 50) == Decimal("16.67")`; the hours are elapsed hours across a clock change (Cairo, 29 to 30 April 2027); rules are sorted on the way in; refused: no rules, six rules, no rule at 0, the same hours twice, a penalty that drops towards the start, 2161 hours, 101%.
- [x] `applies_until` skips a following rule with the same percent. `free_until` of the one-rule free policy is the start; of a policy that is never free, `None`.
- [x] Implement, run `uv run pytest -q tests/unit/test_cancellation_terms.py`, commit `feat(cancellation): penalty rules`.

### Task CP1.2: tables and migration 0022

**Files:** create `cancellation/models.py`, `cancellation/service.py`, `migrations/versions/0022_cancellation_policies.py`; modify `models_registry.py`, `tours/models.py`, `bookings/models.py`, `tests/factories.py`; test `tests/integration/test_cancellation_migration.py`.

**Produces:** `Tour.cancellation_policy_id: UUID | None`, `Tour.policy` (relationship, `lazy="raise"`); `Booking.cancellation_terms: dict | None`, `free_cancellation: bool`, `cancelled_by: str | None`, `penalty_percent: int | None`, `penalty_amount: Decimal | None`, `Booking.terms -> CancellationTerms` (the copy, else `FALLBACK_TERMS`); `async default_policy(session) -> CancellationPolicy`; `CancellationPolicy.terms -> CancellationTerms`.

- [x] Failing migration test from 0021: the live setting 48 gives Flexible with rules 48/0% and 0/100%; without a row it is 24; with 0 it is one rule 0/0%. Every tour gets it. Pending and accepted bookings that haven't started get a copy; started and finished ones don't. `cancelled_by` comes from the latest `booking.cancelled` audit entry: `traveler_suspended` or no actor → `system`, the booking's own traveler → `traveler`, an admin → `admin`, no entry → empty. Penalties stay empty. Down and up again gives the same.
- [x] Database checks: at most one default (partial unique index), a default is active, hours and percent in range, hours unique per policy; on `bookings`: `cancelled_by` only on cancelled ones, percent and amount together, only on cancelled or no-show, amount between 0 and the total.
- [x] `tours.cancellation_policy_id` stays nullable **and out of `REQUIRED_FOR_REVIEW`** until CP2: the old version still creates tours during this deploy.
- [x] The setting's row stays in `platform_settings`, unused, so that a downgrade or rollback finds it. CP3 deletes it.
- [x] Commit `feat(cancellation): policies, terms on bookings, migration 0022`.

### Task CP1.3: every tour and booking gets its terms

**Files:** modify `tours/{service,repository,schemas,router}.py`, `bookings/service.py`, `settings/schemas.py`; tests `test_cancellation_policy.py` (new), `test_settings.py`, `test_booking_deadlines.py`, `test_public_tours.py`, `test_provider_tours.py`.

- [x] Failing tests: a new tour has the default policy; submitting a tour without one gives it the default; a new booking holds a copy equal to the tour's policy, and changing the policy's name afterwards doesn't change the booking; the public tour has `cancellation_terms` and `cancellation_policy: null` even when the provider wrote text, while the provider and the admin still see that text; a date's `cancellation_deadline` is its last free moment.
- [x] `cancellation_cutoff_hours` leaves `PlatformSettings`: `GET` doesn't show it, `PATCH` answers 422.
- [x] Commit `feat(cancellation): tours and bookings carry their terms`.

### Task CP1.4: the penalty when cancelling

**Files:** modify `bookings/{workflow,service,schemas,router,states}.py`, `core/error_catalog.py`, `users/admin.py`; tests `test_cancellation_penalty.py` (new), `test_booking_workflow.py`, `test_booking_races.py`, `test_published_events.py`.

**Interfaces:** `apply_action(..., cancelled_by: CancelledBy | None, confirmed_penalty: Decimal | None)`; `cutoff_hours` goes. `BookingCancel.confirmed_penalty: Decimal = 0`. New error `409 CANCELLATION_PENALTY_CHANGED` with `{penalty_percent, penalty_amount}` in `details`. `CANCELLATION_WINDOW_CLOSED` now means "the tour has started".

- [x] Failing tests: C "Cancellation rules", row by row, with the saved `cancelled_by`, percent and amount; one second before and after each limit; cancelling late without a body is refused and changes nothing; with the right amount it works, frees the places and saves the penalty; a wrong amount in either direction is refused; a request accepted meanwhile is refused with the new amount; two people cancel at once and one penalty is saved; an open booking without terms uses the fallback.
- [x] No-show sets 100%. Corrected to completed clears it; the opposite correction sets 100%.
- [x] The traveler's booking gains `cancellation_now: {penalty_percent, penalty_amount, applies_until} | null` (null once it can't be cancelled). Every booking response gains `cancellation_terms`, `free_cancellation`, `cancelled_by`, `penalty_percent`, `penalty_amount`.
- [x] The audit entry carries `cancelled_by`, `penalty_percent` and `penalty_amount` as metadata, never the reason.
- [x] Commit `feat(cancellation): late cancellation with a recorded penalty`.

### Task CP1.5: a moved start makes cancelling free

**Files:** modify `tours/moderation.py`, `bookings/repository.py`; tests `test_tour_times_api.py`.

- [x] Failing tests: after an admin moves a start, the date's pending and accepted bookings have `free_cancellation`, and a late cancellation costs 0; bookings of other dates, finished bookings and bookings made afterwards don't; saving the same time changes nothing; a no-show on such a booking still counts 100%.
- [x] A `tzdata` refresh doesn't set it: the local time stays what the traveler booked.
- [x] Commit `feat(cancellation): free cancellation after a moved start`.

### Task CP1.6: events and emails

**Files:** modify `contracts/events.py`, `bookings/events.py`, `notifications/subscriptions.py`, `notification_config/*`; tests `test_subscriptions.py`, `test_templates.py`, `test_booking_notifications.py`.

- [x] `BookingCancelledData` and `BookingNoShowData` gain optional `penalty_percent: int | None` and `penalty_amount: Decimal | None`. An old payload without them still parses.
- [x] A rule may say `to_actor = true`: the only exception to "nobody is told about their own action". New template `booking_cancelled_confirmation`, email only, for a traveler who cancelled themselves.
- [x] Cancellation and no-show emails name the penalty when it is known, and that nothing is charged on the website. The moved-start email says cancelling is free until the new start.
- [x] Commit `feat(cancellation): penalty in events and emails`.

### Task CP1.7: the website

**Files:** create `frontend/src/features/cancellation/{terms.ts,terms.test.ts,CancellationTerms.tsx}`; modify the tour, booking, provider, admin and settings pages, `api/errors.ts`, the audit log's labels, `components/ui/action-dialog.tsx`; tests beside them.

- [x] `terms.ts` turns terms into rows: "Until Feb 13, 2027, 9:00 AM (Cairo time)" → "Free", "After that, until …" → "50%", "After that, until the start" → "100%"; without a departure, "Up to 7 days before the start". Rows with an equal penalty join; periods that are over are marked.
- [x] Tour page: name, description, table. Booking form: the same with the dates of the chosen departure and what the total would cost. Booking page: the penalty now and when it changes; afterwards who cancelled and the recorded penalty.
- [x] The cancel window shows the amount and sends it. On `CANCELLATION_PENALTY_CHANGED` it stays open, shows the new amount and asks again.
- [x] The provider's tour form loses the free text; it shows the policy, and the old text with the note that travelers no longer see it. The settings page loses the hours.
- [x] Every new field is read as optional, so the new website works with the old API for the minutes between two deploys.
- [x] Commit `feat(cancellation): website shows policy and penalty`.

### Task CP1.8: documents and the whole check

- [x] `docs/adr/0012-cancellation-policies.md`; README, threat model (a hidden penalty); regenerate the contract files.
- [x] A browser journey cancels a booking for free and one with a penalty.
- [x] Backend and frontend checks as in `.github/workflows/ci.yml`, then a self-review of the branch against Review Focus. PR, CI green, Ahmed's go, stop.

**Ahmed's test:** cancel one booking early and one late, and check the penalty shown and saved.

---

## Phase CP2: choosing a policy (PR `feat/cancellation-cp2-choice`)

### Task CP2.1: migration 0023

- [x] Add Moderate (168/0%, 24/50%, 0/100%) and Strict (336/0%, 168/50%, 0/100%), skipping a name that exists.
- [x] Give Flexible to tours that still have no policy and a copy to open bookings that still have no terms (rows of the CP1 deploy). Then add `cancellation_policy_id` to `REQUIRED_FOR_REVIEW` and its database check: the CP1 version always sets it.
- [x] Test both directions, including a tour the old version left without a policy.

### Task CP2.2: admin routes

- [x] `GET`, `POST /admin/cancellation-policies` and `PATCH …/{id}` (`name`, `description`, `is_active`, `is_default`). Sending `rules` in a `PATCH` answers 422.
- [x] Setting a default takes the flag from the old one in the same transaction, under one advisory lock. The default can't be deactivated, and an inactive policy can't become it: `409 CANCELLATION_POLICY_INACTIVE`. A taken name gives 409.
- [x] Audit: `cancellation_policy.created` and `.updated`. Tests: two admins set a default at once and exactly one stays; the access matrix.

### Task CP2.3: the provider's choice

- [x] `GET /cancellation-policies` (active ones, with their rules) and `PUT /provider/tours/{id}/cancellation-policy {policy_id}`.
- [x] Allowed while the tour is draft, rejected, unpublished or published; `409 TOUR_NOT_EDITABLE` while it waits for approval, is hidden or archived. An inactive policy gives `409 CANCELLATION_POLICY_INACTIVE`, unless the tour already has it. No new approval. Audited as `tour.policy_changed`.
- [x] It takes the tour's row lock, which waits for bookings being made (they hold a shared lock on the tour).

### Task CP2.4: the check at booking

- [x] `BookingCreate.cancellation_policy_id: UUID | None`. A different current policy gives `409 CANCELLATION_POLICY_CHANGED` with the new terms in `details`. Left out, it isn't checked (old tabs).
- [x] It is not a column: `create` leaves it out of `Booking(**…)`, and `_replay` compares it with the copy's `policy_id`, so a repeated request still returns the first booking after the provider changed the policy.
- [x] Race test: a provider changes the policy while a traveler books; the booking's copy is the one the traveler saw, or the request is refused.

### Task CP2.5: analytics

- [x] `booking_cancelled` gains `cancelled_by` and `penalty_percent`; the offer history's values gain the policy's id and its free hours. Unknown in old rows, never 0. Regenerate the catalog.

### Task CP2.6: website and check

- [x] Admin page "Cancellation policies": list, create with one to five rules and a live preview, correct the text, activate, set the default. Provider: a choice on the tour with a preview, outside the form that needs approval. Booking form: sends the policy it showed, and on a change shows the new one before asking again.
- [x] Journey, docs, review, PR, stop.

**Ahmed's test:** create a policy, choose it for a tour, and check that an older booking keeps its terms.

---

## Phase CP3: provider cancellation (PR `feat/cancellation-cp3-provider`)

### Task CP3.1: the route

- [x] `POST /provider/bookings/{id}/cancel {reason}`: approved providers, own bookings, accepted, before the start. Penalty 0, `cancelled_by = provider`, a required reason. It holds the provider's approval like the other answers (`_lock_for_answer`). Pending gives `409 INVALID_STATE_TRANSITION` (they reject it instead); after the start `409 CANCELLATION_WINDOW_CLOSED`.
- [x] Rate limited like booking requests: a provider with many bookings must not send a flood of emails. Tests: the suspended provider, another provider's booking, both sides cancelling at once.

### Task CP3.2: emails and the filter

- [x] The traveler's email says the provider cancelled, the reason, that it costs nothing, and links to similar tours. The template from CP1 already words `provider`; check it with a real booking.
- [x] `GET /admin/bookings?cancelled_by=` and the filter on the admin's list.

### Task CP3.3: website

- [x] The provider's Cancel button with the reason field, "The traveler reads it", in place of the text that only our team can cancel.

### Task CP3.4: the old fields go

- [ ] Migration 0024 drops `tours.cancellation_policy` and deletes the `cancellation_cutoff_hours` row. The API loses the text field and `cancellation_deadline`. The CP2 version still selects the column while CP3 starts, so CP3 ships in **two deploys**: first the code that stops using the text column, then the migration that drops it.
- [ ] Downgrade adds the column back, empty; the PR says that the old texts are gone for good. Export them first and give Ahmed the file.
- [ ] Journey, docs, review, PR, stop. Payments can start after this.

**Ahmed's test:** cancel an accepted booking as a provider, and check the traveler's email.
