# Event contracts

Domain events the marketplace publishes through its outbox. The models live in
`backend/app/contracts/events.py`; the `*.schema.json` files here are generated
from them (`uv run python scripts/export_events.py`, `--check` in tests) and
must not be edited by hand.

## Envelope

Every event is stored and transported as `Envelope.schema.json`: `id` (UUID),
`type`, `version`, `source`, `occurred_at`, `actor_id` (null for the system),
`correlation_id` (the request id), `dedupe_key` (set for events that may be
published twice, such as reminders) and `data`, whose shape is
`<type>.schema.json`.

## Versioning

`version` starts at 1. A breaking change to `data` (removing or retyping a
field) means a new version. Adding an optional field is not breaking.
Consumers accept the versions they know and dead-letter the rest
(`UnknownEvent`).

## Rules

- `Recipient.email` is always the account email, never a booking's `contact_email`.
- `total_price` is a string in USD, for example `"150.00"`.
- Contracts import only the standard library and pydantic.

## Changes

- **2026-12-20, booking fixes B1:** new `BookingExpired` (`reason`: `no_answer` or
  `date_passed`) for requests the system closes because nobody answered in time. It goes to the
  traveler (email and in the app) and the provider (in the app). `BookingRejected` is now only
  sent for a provider's no and for a suspended provider (`provider_unavailable`); its `cause`
  still lists `no_answer` so events queued before B1 parse, but nothing sends it any more.
  See [the booking model design](../superpowers/specs/2026-12-20-booking-model-design.md).
- **2026-12-20, booking fixes B2:** tours have a time zone and every date a start time.
  `BookingSummary` gains optional `starts_at`, `start_time` and `time_zone`, and
  `TourDateApproaching` an optional `starts_at`; both stay optional so events queued before B2
  parse. `TourDateApproaching` now fires within 24 hours before the start. New `TourTimeChanged`
  (`old_starts_at`, `new_starts_at`) tells the traveler when our team moves the start of a date
  they booked. See [ADR 9](../adr/0009-booking-time-model.md).

- **2026-12-20, booking fixes B3:** new `BookingNoShow` (`marked_by`), `BookingCompletionDue`
  (`auto_complete_at`, to the provider once a tour has ended) and `BookingProblemReported`
  (without the traveler's words; to the provider, and to every admin through their own
  subscriber). `BookingCompleted` gains an optional `completed_by` (`system` when it completed
  by itself). Review reminders now count from the booking's `completed_at`.

- **2026-12-22, analytics AN1:** `BookingCreated` gains an optional `seats_before`: the places left
  on the date just before the request. Analytics counts the seven booking events
  ([docs/analytics](../analytics/README.md)); nothing else about them changed.

- **2026-12-22, cancellation policies CP3:** providers can cancel accepted bookings, so
  `BookingCancelled` now also comes with `cancelled_by: provider`. It gains an optional
  `destination`, the slug of the tour's destination.

## Audit entries

`AuditEntry.schema.json` (from `backend/app/contracts/audit.py`) is not an event. It is what
modules write to the audit log, and what would travel through the outbox if the audit log became
its own service: see [docs/audit](../audit/README.md).
