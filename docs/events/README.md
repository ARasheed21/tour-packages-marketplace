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
