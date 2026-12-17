# Notification Service — Design

Date: 2026-12-17 · Status: **approved by Ahmed 2026-12-17** · Repo: `ARasheed21/tour-packages-marketplace` (main at `f85097d`)

---

## 1. Intent and why

The marketplace is the main application. Around it we grow **reusable helper services** with clear APIs, their own responsibilities and event-based integration, so that each one can later serve a hotel booking, restaurant reservation, event or e-learning project. The notification service is the first one.

It does two jobs:

1. **For the marketplace:** tell people what happened to them (a booking was accepted, a tour was approved, a tour is tomorrow) by email and in an in-app inbox, reliably, with retries, failover between email providers, and user preferences.
2. **For Ahmed's portfolio and learning:** a real, working example of message queues, background workers, retry policies with exponential backoff, dead-letter handling, templates, preferences, provider failover, delivery tracking and idempotency, built so it can be pulled out into its own service later without changing its contract.

What it replaces: today each module builds its own emails (`bookings/emails.py`) and sends them in FastAPI background tasks (`bookings/delivery.py`, `core/email.py:send_quietly`). If the send fails or the server restarts, the email is lost and nobody can see that it happened. Only bookings send anything; tour and provider decisions, reviews and reminders tell nobody.

## 2. Goals, non-goals, anti-goals

**Goals**

- G1. The marketplace **publishes domain events** (`BookingAccepted`, `TourApproved`, ...) in the same database transaction as the change. If the change is saved, the event is saved; if it rolls back, there is no event.
- G2. A **notifications module** consumes those events and turns them into notifications, using only the event's data. It never reads or imports marketplace tables or code. A test enforces this.
- G3. **Channels:** email and in-app in this project. SMS and push have a defined slot in the design (channel interface, preference column, delivery row) but no provider yet.
- G4. **Reliable email:** durable queue in Postgres, background worker, retries with exponential backoff and jitter, dead-letter state, failover Gmail Apps Script → Mailjet, quota awareness, delivery status and every attempt recorded.
- G5. **Idempotency** at every step: the same event never makes two notifications; the same API call with the same key never makes two; the same delivery is never sent by two workers at once.
- G6. **In-app inbox** with a bell in the website header, unread count, mark as read, mark all as read.
- G7. **Preferences:** each person chooses, per category, whether they also get emails. Account and security messages can't be turned off.
- G8. **Templates** per notification type, channel and locale, kept in the repository and reviewed like code.
- G9. **Admin visibility:** list deliveries by status, see attempts, retry dead ones, send an announcement.
- G10. **Extraction-ready:** the event contract, the HTTP API and the module boundary are the same ones a separate service would have.

**Non-goals (this project)**

- SMS and push delivery (no free, card-free provider worth wiring now; Web Push is the likely first follow-up).
- A separate deployed service, a message broker (RabbitMQ, Kafka, Redis), or WebSockets/SSE.
- Admin editing of templates in the browser (templates are files; a DB-backed editor can come later).
- HTML emails (stay plain text like today; the template format leaves room for an HTML part).
- Moving password-reset codes and error alerts onto the queue. They keep their direct path, because a reset code must not be stored in a table. They do gain provider failover (§9.4).

**Anti-goals (would be a failure even if it works)**

- Anything that needs a credit card or a paid plan, or keeps the free server and database awake all the time (§3).
- An email sent to an address a traveler typed into a booking form. Emails go only to the address of an account, exactly as today (`bookings/emails.py` docstring).
- A notification that leaks personal data into logs, audit metadata or another person's inbox.
- A booking or tour action that fails, or gets slower, because email is slow or down.

## 3. Constraints

| Constraint | Consequence for the design |
| --- | --- |
| Hosting stays free with no card: Railway Free (API) + Neon Free (Postgres) + GitHub Actions. | No broker, no second always-on service. The queue is Postgres; the worker runs inside the API process. |
| Railway Free: $5 credit a month, 0.5 GB RAM a service, services **sleep after 5–10 min without outbound traffic**; **no cron** on Free. ([Railway free plan](https://docs.railway.com/pricing/free-plan)) | The worker must not poll the database while there is nothing to do, or the server never sleeps and the credit runs out. Scheduled work (reminders, late retries) is triggered from outside by a GitHub Actions schedule. |
| Neon Free: **100 CU-hours a month** (about 400 hours at 0.25 CU, of a 730-hour month), compute suspends after 5 min idle, 1 GB storage. ([Neon limits](https://neon.com/faqs/free-plan-limits-and-quotas)) | Same rule: the database has to be asleep more than half the time. Retention jobs keep the new tables small. |
| Today the booking-expiry loop runs every 15 min when hosted (`BOOKING_EXPIRY_INTERVAL_SECONDS=900`, `docs/runbooks/deploy.md`) and the uptime check every 3 hours (`.github/workflows/uptime.yml`). | Each run wakes Neon for ~5 min. Together that is already about 60 CU-hours a month. §11 moves expiry onto the new scheduled tick so the new work fits. |
| Email providers: Gmail Apps Script (`scripts/gmail_sender.gs`, ~100 recipients a day), Mailjet (200 a day on free). | Failover with per-provider quota tracking. Announcements are in-app only. A per-recipient daily email cap carries over from `BOOKING_EMAILS` (50/day). |
| Stack: Python 3.12, FastAPI, SQLAlchemy 2 async, asyncpg, Alembic, Postgres 17, pydantic-settings, structlog, Prometheus client; React 19 + TanStack Query + openapi-fetch. | Built with the same layers and conventions (router / service / repository, `RequestModel`, error catalog, access matrix, generated OpenAPI). One new backend dependency: `jinja2` (sandboxed templates). |
| Project rules: times in UTC, USD only, one PR per phase merged by Claude once CI is green, stop after each phase for Ahmed to test. | §13 delivery order is four phases, four PRs. |

## 4. Approaches considered

| | Approach | Trade-offs | Verdict |
| --- | --- | --- | --- |
| **A** | **Transactional outbox + Postgres queue + in-process worker**, separate `notifications` module behind an event contract. | Durable and exactly-once from change to notification (same transaction). No new infrastructure, costs nothing. Teaches every concept on the list. Scales to a few thousand messages a day, which is far more than the email quotas anyway. | **Chosen** (agreed in the project chat). |
| B | Keep calling email code directly after the commit (today's design), just add a table for status. | Smallest change, but a crash between commit and send still loses the message, and the marketplace keeps knowing about email. Not reusable. | Rejected. |
| C | External broker/queue (Redis Streams, RabbitMQ, Upstash QStash). | Industry-standard, but each is another free tier to babysit, and the "publish only if the transaction commits" guarantee still needs an outbox. | Rejected for now; the outbox relay is the place to plug one in later. |
| D | Separate notification service deployed now. | The "real" end state, but needs a third Railway service, service-to-service auth and an HTTP outbox relay, and doubles the wake-ups. | Later. A is designed so D is a cut along an existing seam (§12). |

## 5. Architecture overview

```text
 marketplace modules (bookings, tours, providers, reviews, users)
        │  publish(session, Event)  — same transaction as the change
        ▼
 ┌────────────────────┐        app/contracts/events.py  (pydantic models, versioned,
 │ event_outbox table │        exported as JSON Schema to docs/events/)
 └────────┬───────────┘
          │  OutboxRelay (core): claim with FOR UPDATE SKIP LOCKED, call subscribers
          ▼
 ┌──────────────────────────────── notifications module ────────────────────────────────┐
 │ consume(event) ─► subscriptions.toml: which template, which recipient, which channels │
 │        │                                                                             │
 │        ▼  ingest(NotificationRequest)  ◄── also: POST /admin/notifications (direct)  │
 │  preferences + caps ─► render templates (Jinja2 sandbox) ─► notifications row        │
 │                                                     └─► notification_deliveries rows │
 │                                                                                      │
 │ DeliveryStep:  claim due deliveries  (SKIP LOCKED, lease) ─► channel.send()          │
 │   EmailChannel: Gmail script → Mailjet (failover, breaker, quota) ─► attempts rows   │
 │   InAppChannel: nothing to send — the row is the inbox item                          │
 │   success → sent · transient → failed + backoff · permanent / too many → dead        │
 └──────────────────────────────────────────────────────────────────────────────────────┘
          ▲                         ▲
   wake-up after commit      POST /internal/tick  (GitHub Actions, every 2 hours)
   (in-process event)        runs: booking expiry, reminders, drain queues, retention
```

Everything runs in the one API process on Railway. Two triggers make the worker run: (1) any commit that published an event wakes it immediately, so a booking email goes out within seconds; (2) the scheduled tick catches up on anything due while the server slept (late retries, reminders). When the queues are empty and nothing is due soon, the worker waits without touching the database, so Railway and Neon can sleep.

## 6. Module boundaries

```text
backend/app/contracts/                 Shared kernel. Imports nothing from app.modules or app.core.
  events.py                            Event envelope + one pydantic model per event type.
  notifications.py                     NotificationRequest, Recipient, Channel, Priority (the API DTOs a
                                       separate service would publish as a client package).
backend/app/core/outbox.py             OutboxEvent model, publish(), OutboxRelay, wake-up hook. Generic.
backend/app/core/worker.py             Worker(steps): run_once / drain / run_forever, the idle rule.
backend/app/core/jobs.py               The tick: a list of named jobs with a time budget.
backend/app/modules/notifications/     The service. May import app.core and app.contracts only.
  models.py repository.py service.py router.py schemas.py
  templates.py                         Template registry + sandboxed rendering.
  subscriptions.py                     Loads subscriptions.toml, maps an event to NotificationRequests.
  preferences.py                       Categories, defaults, locked categories.
  channels/{base,email,in_app}.py      Channel protocol and the two channels.
  delivery.py                          DeliveryStep: claim, send, record, backoff, dead-letter.
  ports.py                             RecipientDirectory protocol (host provides the implementation).
backend/app/notification_config/       Marketplace-specific configuration, read by the module at startup.
  subscriptions.toml                   Event → template/recipient/channel rules.
  templates/<type>.<locale>.toml       Texts.
backend/app/modules/<x>/events.py      Each marketplace module builds the events it publishes.
backend/app/integrations/notifications.py
                                       The marketplace side of the seam: RecipientDirectory over users,
                                       announcement fan-out, reminder scans.
```

**Rule (enforced by `tests/contract/test_boundaries.py`):** `app/modules/notifications/**` and `app/contracts/**` import nothing from `app.modules.*` (other than `notifications` itself) or `app.integrations`. `app/contracts/**` imports nothing from `app.*` at all. Marketplace modules may import `app.contracts` and `app.core.outbox`, never `app.modules.notifications` internals, except routers mounting it in `main.py` and `app/integrations/`.

## 7. The event contract

### 7.1 Envelope

Every event is stored and (later) transported as this JSON:

```json
{
  "id": "01939b2e-...-uuid7",
  "type": "BookingAccepted",
  "version": 1,
  "source": "tour-marketplace",
  "occurred_at": "2026-12-17T10:30:00Z",
  "actor_id": "01938...",           // user who caused it; null for the system (expiry, reminders)
  "correlation_id": "req_abc123",   // the request id, so logs can be joined
  "dedupe_key": null,               // set for events that may be published twice (reminders)
  "data": { ... }                   // the event-specific payload below
}
```

- `id` is a UUIDv7 (time-ordered, same as every primary key in the repo).
- `version` starts at 1. A breaking change to `data` means a new version; consumers must accept the versions they know and dead-letter the rest. Adding an optional field is not breaking.
- Events carry **what a consumer needs to act without asking back**: ids, display names, dates, and a `Recipient` block for each party.

```json
"Recipient": { "user_id": "uuid", "email": "account email", "name": "Display name", "locale": "en" }
```

`email` is always the account's email (never `contact_email` from the booking form). `locale` is `"en"` for everyone until users get a language setting.

### 7.2 Event catalogue (v1)

`B` below is the booking summary: `{ booking_id, tour_id, tour_title, tour_date (YYYY-MM-DD), travelers, total_price (string, USD) }`.

| Event | Published by (file, moment) | `data` | Today's behaviour it replaces / adds |
| --- | --- | --- | --- |
| `ProviderApproved` | `providers/service.py` `approve` | `provider_id, business_name, provider: Recipient` | New: provider is told. |
| `ProviderRejected` | `providers/service.py` `reject` | `provider_id, business_name, reason, provider` | New. |
| `TourApproved` | `tours/moderation.py` `approve` | `tour_id, tour_title, provider` | New. |
| `TourRejected` | `tours/moderation.py` `act(reject)` | `tour_id, tour_title, reason, provider` | New. |
| `BookingCreated` | `bookings/service.py` `create` (not on idempotent replay) | `B, provider` | Replaces `request_email`. No traveler contact details (as today). |
| `BookingAccepted` | `bookings/workflow.py` `apply_action` | `B, note, traveler, provider` | Replaces `answer_email` (accepted). |
| `BookingRejected` | `apply_action` (reject, expire) and `reject_pending_of_provider` | `B, note, cause: provider \| no_answer \| provider_unavailable, traveler, provider` | Replaces `answer_email` (rejected) and the expiry/suspension emails. |
| `BookingCancelled` | `apply_action` (cancel) | `B, reason, cancelled_by: traveler \| provider \| admin \| system, traveler, provider` | Replaces both `cancelled_email_*`. **Adds** the provider email when a traveler cancels (offered earlier, never built). |
| `BookingCompleted` | `apply_action` (complete) | `B, traveler, provider` | New: "How was it? Leave a review." |
| `TourDateApproaching` | reminder scan in the tick (§11) | `B, starts_on, traveler, provider`; `dedupe_key = "TourDateApproaching:<booking_id>"` | New: day-before reminder. |
| `ReviewReminderDue` | reminder scan in the tick | `B, traveler`; `dedupe_key = "ReviewReminderDue:<booking_id>"` | New: 3 days after completion if still no review. |
| `ReviewSubmitted` | `reviews/service.py` `create` | `review_id, tour_id, tour_title, rating, provider` | New: provider is told. |
| `AnnouncementPublished` | `POST /admin/announcements` | `announcement_id, title, body, audience: all \| travelers \| providers` | New. Fan-out in §8.5. |

Publishing happens **inside the function that makes the change, before its commit**. For `apply_action`, which already receives the session and is committed by the caller, it means every path (traveler, provider, admin, expiry, suspension) publishes the same event with no extra code at the call sites.

### 7.3 The outbox table

`event_outbox` (the name avoids the `outbox` email fixture in `tests/conftest.py`):

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid PK | = envelope id |
| `type`, `version` | text, int | |
| `payload` | jsonb | the whole envelope |
| `dedupe_key` | text NULL, **unique** | `INSERT ... ON CONFLICT (dedupe_key) DO NOTHING` |
| `status` | enum `pending, processed, dead` | |
| `attempts` | int default 0 | |
| `available_at` | timestamptz | for backoff after a consumer error |
| `last_error` | text NULL | exception class name and our own message only, never the payload |
| `created_at`, `processed_at` | timestamptz | |

Index: partial on `(available_at)` where `status = 'pending'`.

### 7.4 The relay

`OutboxRelay.run_batch(limit=50)` in one transaction: `SELECT ... WHERE status='pending' AND available_at <= now() ORDER BY available_at, id LIMIT 50 FOR UPDATE SKIP LOCKED`; for each event, inside a SAVEPOINT, call every subscriber registered for its `type`; on success mark `processed`; on error roll back the savepoint, `attempts += 1`, `available_at = now() + backoff(attempts)`, and after **5** attempts `dead`. One bad event never blocks the others. Because the notification rows are written in the same transaction that marks the event processed, **an event produces its notifications exactly once**.

Today there is one subscriber (notifications). When a second consumer appears, the table gets a per-consumer progress table; not needed now (YAGNI, noted in the ADR).

## 8. The notifications module

### 8.1 Data model

**`notifications`** — one message to one person (the inbox item when it has an in-app part).

| Column | Notes |
| --- | --- |
| `id` uuid PK | |
| `recipient_id` text | external id (a marketplace user id as text); the service never joins it to `users` |
| `type` text | = template key, e.g. `booking_accepted` |
| `category` enum | `account, bookings, tours, reviews, reminders, announcements` |
| `priority` enum | `high` (account, bookings), `normal` (tours, reviews, reminders), `low` (announcements) |
| `data` jsonb | the variables the templates used (for audit and re-render) |
| `title`, `body`, `link` | rendered in-app texts; `link` is a site path like `/account/bookings/<id>` |
| `in_app` bool | shown in the inbox |
| `read_at` timestamptz NULL | |
| `source_event_id` uuid NULL | the outbox event it came from |
| `idempotency_key` text **unique** | `evt:<event_id>:<type>:<recipient_id>` or `api:<caller>:<Idempotency-Key>` |
| `request_hash` text NULL | sha256 of the direct API body, for `IDEMPOTENCY_CONFLICT` |
| `created_at` | |

Indexes: `(recipient_id, created_at DESC, id DESC) WHERE in_app` for the inbox (keyset pagination like the rest of the API, ADR 0004); `(recipient_id) WHERE in_app AND read_at IS NULL` for the unread count.

**`notification_deliveries`** — one channel of one notification.

| Column | Notes |
| --- | --- |
| `id` uuid PK, `notification_id` FK cascade | unique `(notification_id, channel)` |
| `channel` enum | `email, in_app, sms, push` (sms/push unused) |
| `address` text NULL | the email address; nulled by retention 30 days after a final state |
| `subject`, `body` | rendered at ingest, so the worker never needs templates |
| `status` enum | `pending, sending, sent, failed, dead, skipped` |
| `skip_reason` text NULL | `preference_off`, `daily_cap`, `no_address`, `channel_unavailable` |
| `priority` enum | copied from the notification, for the claim order |
| `attempts` int | |
| `next_attempt_at` timestamptz | |
| `lease_until` timestamptz NULL | while `sending` |
| `provider` text NULL | which sender delivered it |
| `provider_message_id` text NULL | Mailjet's message id when present |
| `last_error_code` text NULL | e.g. `daily_limit`, `send-0008`, `timeout` |
| `sent_at`, `created_at`, `updated_at` | |

Index: partial `(priority, next_attempt_at) WHERE status IN ('pending','failed','sending')`.

In-app deliveries are created directly as `sent` (the row in `notifications` is the delivery); they exist so that delivery reporting is uniform per channel.

**`notification_attempts`** — the history, one row per try of one provider: `id, delivery_id FK cascade, attempt (int), provider, started_at, finished_at, outcome (sent | transient | permanent | quota), error_code`. Never holds the address or body.

**`notification_preferences`** — PK `(recipient_id, category, channel)`, `enabled bool`, `updated_at`. A missing row means the category default (§8.4).

**`announcements`** lives on the marketplace side (`app/integrations`): `id, title, body, audience, created_by, created_at`. It is marketplace data; the service only sees the event.

### 8.2 Templates

Files in `app/notification_config/templates/`, one per type and locale, TOML (parsed with the standard library's `tomllib`):

```toml
# booking_accepted.en.toml
category = "bookings"
channels = ["in_app", "email"]          # defaults; preferences may remove email

[in_app]
title = "Booking accepted"
body  = "{{ tour_title }} on {{ tour_date | date }} is confirmed for {{ travelers }} {{ 'traveler' if travelers == 1 else 'travelers' }}."
link  = "/account/bookings/{{ booking_id }}"

[email]
subject = "Your booking request was accepted"
body = """
Your booking request was accepted.

Tour: {{ tour_title }}
Date: {{ tour_date | date }}
Travelers: {{ travelers }}
{% if note %}
Message from the provider: {{ note }}
{% endif %}
See your booking: {{ site_url }}{{ link }}
"""
```

- Rendered with `jinja2.sandbox.SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)`; text only. A missing variable is an error at ingest, so the event is retried and then dead-lettered with `last_error = "TemplateError: booking_accepted.email.body"`, never sent half-filled.
- Filters: `date` (`17 December 2026`, UTC), `money` (`USD 150.00`).
- Locale fallback: `<type>.<locale>.toml` → `<type>.en.toml`. The registry loads and **compiles every template at startup**; a broken template fails the app's start and a unit test renders every template with sample data from `tests/fixtures/notification_samples.toml`.
- `site_url` and `link` are always available; `site_url` is the new `SITE_URL` setting (`https://tour-packages.ara4eed21.workers.dev` hosted).

The texts for all 13 types are written in Phase N2/N3 from the current wording in `bookings/emails.py` where one exists (§13).

### 8.3 Subscriptions (event → notifications)

`app/notification_config/subscriptions.toml` is the only place that says who hears about what:

```toml
[[rule]]
event = "BookingAccepted"
template = "booking_accepted"
recipient = "traveler"                 # a Recipient field in the event's data

[[rule]]
event = "BookingCancelled"
template = "booking_cancelled"
recipient = "provider"

[[rule]]
event = "BookingCancelled"
template = "booking_cancelled"
recipient = "traveler"
```

Rules:

1. **The actor is never told about their own action.** A recipient whose `user_id` equals the envelope's `actor_id` is skipped. This one rule gives the right behaviour for every cancel path: a traveler who cancels is not emailed, the provider is; an admin cancel tells both; expiry (actor `null`) tells the traveler.
2. A rule may set `channels = [...]` to narrow the template's defaults (e.g. provider-side reminders in-app only).
   A rule may also set `unless = { field = [values] }` to skip itself on certain event values. The one use in v1: when an admin suspends a traveler, their open bookings are cancelled with `cancelled_by = "system"`, and the traveler rule for `BookingCancelled` has `unless = { cancelled_by = ["system"] }`, so only the provider is told, as today.
3. The template receives the event's `data` flattened with the recipient's own block as `recipient`, plus `site_url`, `event_type`, `cause`/`cancelled_by` where present, so one template can word the variants (`{% if cause == 'no_answer' %}`).
4. Validated at startup against the contracts: unknown event, unknown template or a `recipient` field the event model does not have fails startup and a unit test.

Full v1 rule table: §13 Phase N2 (booking and moderation events) and Phase N3 (reminders, reviews, announcements). Summary: providers hear about `ProviderApproved/Rejected`, `TourApproved/Rejected`, `BookingCreated`, `BookingCancelled`, `ReviewSubmitted`, `TourDateApproaching` (in-app only); travelers hear about `BookingAccepted/Rejected/Cancelled/Completed`, `TourDateApproaching`, `ReviewReminderDue`; everyone in the audience hears about `AnnouncementPublished` (in-app only).

### 8.4 Preferences and caps

| Category | In-app | Email default | Can turn email off? |
| --- | --- | --- | --- |
| `account` (provider approved/rejected) | always | on | **no** (locked) |
| `bookings` | always | on | yes |
| `tours` (moderation) | always | on | yes |
| `reviews` | always | on | yes |
| `reminders` | always | on | yes |
| `announcements` | always | off | no email in v1 |

In-app is never turned off: it is the record of what happened. At ingest, an email delivery whose preference is off is created as `skipped / preference_off` (so the admin view can explain a "missing" email).

**Per-recipient daily email cap:** 50 emails per address per UTC day (carries over `BOOKING_EMAILS = 50/day`), counted from `notification_deliveries` (`channel='email' AND address=... AND created_at >= today`), so it survives restarts and holds across processes. Over it: `skipped / daily_cap`. The old per-causer limit goes away; booking creation is already limited to 10 a minute and by `TOO_MANY_OPEN_REQUESTS`.

### 8.5 Ingest

`NotificationService.ingest(request: NotificationRequest) -> IngestResult` is the single entry point used by the event consumer, the direct API and announcement fan-out:

1. Resolve the recipient: the request's `recipient` block, else `RecipientDirectory.resolve(recipient_id)` (a port; the marketplace implements it over `users` in `app/integrations/notifications.py`; an extracted service would call the host or require the block).
2. Load the template; decide channels = template defaults ∩ rule channels ∩ request channel (if given) − preference-off − channels with no address/provider.
3. Render everything (in-app texts, email subject/body).
4. `INSERT notifications ... ON CONFLICT (idempotency_key) DO NOTHING RETURNING id`. If nothing came back, it is a duplicate: return the existing id (direct API: compare `request_hash`, `409 IDEMPOTENCY_CONFLICT` if different).
5. Insert one delivery per channel: in-app `sent`; email `pending` with `next_attempt_at = now()` or `skipped`.

**Announcements:** `POST /admin/announcements` saves the announcement and publishes `AnnouncementPublished` in one transaction. Its marketplace-side subscriber (`app/integrations`) reads the audience's active users in pages of 500 (keyset on id) and calls `ingest` for each with `idempotency_key = evt:<event_id>:announcement:<user_id>`, so a retried event continues where it stopped without duplicates. In-app only.

## 9. Delivery

### 9.1 Claiming work (the queue)

```sql
-- in one short transaction, then commit before sending
SELECT id FROM notification_deliveries
WHERE (status IN ('pending','failed') AND next_attempt_at <= now())
   OR (status = 'sending' AND lease_until < now())          -- a worker died mid-send
ORDER BY priority, next_attempt_at
LIMIT :batch                                                  -- 20
FOR UPDATE SKIP LOCKED;

UPDATE notification_deliveries
SET status='sending', attempts = attempts + 1, lease_until = now() + interval '2 minutes'
WHERE id = ANY(:ids) RETURNING ...;
```

The send happens **after the commit, holding no connection** (the same habit as `bookings/delivery.py`). The result is written in a second short transaction that only updates a row still `sending` with the same `attempts` value (a guard against a worker that came back after its lease expired).

**Delivery guarantee:** at-least-once. Two workers can never hold the same delivery (row lock + lease), but a crash after the provider accepted and before the result is saved means the email is sent again after the lease. That window is a few milliseconds and is documented; Mailjet gets `CustomID = delivery id` so a duplicate can be traced.

### 9.2 Retries, backoff and dead-letter

| Failed attempt | Next try after (± 20 % jitter) |
| --- | --- |
| 1 | 1 minute |
| 2 | 4 minutes |
| 3 | 16 minutes |
| 4 | ~1 hour |
| 5 | ~4 hours |
| 6 | → `dead` |

`delay = min(60s × 4^(n-1), 6h) × uniform(0.8, 1.2)`. Constants live in `notifications/delivery.py` (`MAX_ATTEMPTS = 6`). Outcomes:

- **sent** → `sent`, `sent_at`, `provider`.
- **transient** (timeout, connection error, 5xx, `script_failed`, Mailjet 429) on every provider → `failed`, `next_attempt_at = now + delay`; at attempt 6 → `dead`.
- **permanent** (`bad_address`, Mailjet 400 for the recipient) → `dead` at once.
- **quota** on every configured provider → back to `pending` with `next_attempt_at` = next UTC midnight + up to 10 min jitter, and **`attempts` is given back** (a full quota is not the message's fault).

`dead` is the dead-letter state. Admins see it and can retry (`POST /admin/notifications/{id}/retry` puts its failed/dead deliveries back to `pending` with `attempts = 0`; the attempt history stays). A metric and a log line `notification_dead` fire; when `ALERT_EMAIL` is set, the existing error-alert path sends at most one "deliveries are failing" email an hour.

### 9.3 Email providers and failover

`EmailChannel` holds an ordered list of named senders, from the new `EMAIL_PROVIDERS` setting, default `gmail_script,mailjet`; a provider is only in the list when its settings are complete (the same checks as `Settings._complete`). With none configured, the `LoggingEmailSender` is the only "provider" and every email is `sent` with `provider = "log"` (local development, as today).

For one attempt: try provider 1; on **transient** or **quota** try provider 2; on **permanent** stop (another provider will not fix a bad address). Each provider try is one `notification_attempts` row.

Per process, in memory:

- **Circuit breaker:** 3 transient failures in a row → skip that provider for 5 minutes.
- **Quota:** a `daily_limit` answer (Gmail) or 429 with a quota code (Mailjet) → skip that provider until the next UTC midnight.

The classification lives in one function, `classify(exc) -> Outcome`, with a table test over every error the two senders produce today (`EmailRefusedError(status, code)`, `httpx` errors, the Gmail script's `wrong_key | bad_address | daily_limit | script_failed | no_script`).

### 9.4 What stays on the direct path

Password-reset codes and error alerts keep calling `send_quietly` directly, but `create_email_sender()` now returns a `FailoverEmailSender` over the same provider list, so they get failover too. Nothing else calls `send_quietly` after this project.

### 9.5 The worker's life

The worker is generic and lives in core; each module adds a *step* to it:

```python
# app/core/worker.py
class Step(Protocol):
    name: str
    async def run(self, sessions: Sessions) -> StepResult: ...   # StepResult(done: int, next_due: datetime | None)

class Worker:
    def __init__(self, sessions: Sessions, steps: Sequence[Step], clock: Callable[[], datetime] = utc_now): ...
    async def run_once(self) -> dict[str, int]                     # every step once
    async def drain(self, budget_seconds: float) -> dict[str, int] # run_once until nothing was done or the budget ends
    async def run_forever(self, wakeup: asyncio.Event) -> None
```

Steps today: `OutboxRelay` (core, §7.4) and `DeliveryStep` (notifications, §9.1–9.3).

`run_forever`: drain; then take the earliest `next_due` the steps reported. If it is within **15 minutes**, sleep until then (or until woken); otherwise wait **only** for the wake-up event, with no timeout. Waiting does no I/O, so Railway sees no outbound traffic and can sleep. Errors (such as a database that is waking up) are logged and retried after 30 s, at most 5 times in a row before going back to waiting for a wake-up.

**Wake-up:** `publish()` sets `session.info["published"] = True`; a SQLAlchemy `after_commit` listener, installed once in `create_app`, sets `app.state.notification_wakeup` when that flag is on. So the worker runs right after any transaction that published an event, and never after one that did not.

**Start:** `create_app` starts `run_forever` in the lifespan, next to the expiry loop, when `NOTIFICATIONS_WORKER=inline` (default). `off` disables it (tests; or later, a separate worker process started with `python -m app.worker`, which runs the same `run_forever` with a 60 s poll instead of the in-process wake-up).

On startup the worker drains once, so anything queued before a restart or a sleep goes out as soon as the server is up again.

## 10. HTTP API

All under `/api/v1`, following the existing conventions (error envelope, `RequestModel` rejects unknown fields, keyset `Page[...]`, `Idempotency-Key` header as in bookings). Ahmed's proposed endpoints map as noted.

**Signed-in user (any role)** — the inbox is always the caller's own; `recipient_id = str(user.id)`.

| Method & path | Body / query | Answer |
| --- | --- | --- |
| `GET /notifications` *(as proposed)* | `?unread=true&cursor=&limit=` | `Page[NotificationOut]`: `id, type, category, title, body, link, created_at, read_at` |
| `GET /notifications/unread-count` | | `{ "count": 3 }` |
| `POST /notifications/{id}/read` *(as proposed)* | | `204`; idempotent; another person's id → `404 NOT_FOUND` |
| `POST /notifications/read-all` | | `204` |
| `GET /me/notification-preferences` | | `{ "items": [{ "category": "bookings", "email": true, "locked": false }, ...] }` |
| `PUT /me/notification-preferences` | `{ "items": [{ "category": "bookings", "email": false }] }` | the new list; changing a locked category → `422 PREFERENCE_LOCKED` |

**Admin**

| Method & path | Notes |
| --- | --- |
| `POST /admin/notifications` *(proposed as `POST /notifications`)* | Direct send. Body `{ recipient_id, type, channel?: "email" \| "in_app", data }`, header `Idempotency-Key` (optional). `202 { id, deliveries: [{channel, status}] }`. Unknown type → `422 UNKNOWN_TEMPLATE`; data missing a template variable → `422 TEMPLATE_DATA_INVALID` (with the variable name); unknown recipient → `404`. Same key, same body → `202` with the same id; different body → `409 IDEMPOTENCY_CONFLICT`. Kept under `/admin` because every write the marketplace exposes to admins lives there; an extracted service would expose it at `/notifications` to trusted callers. |
| `GET /admin/notifications` | Deliveries joined to their notification. Filters `status, channel, type, recipient_id, date_from, date_to`. `AdminPage[AdminDeliveryOut]` (`total` included). Address masked (`a***@gmail.com`). |
| `GET /admin/notifications/{id}` | The notification, its deliveries and every attempt. |
| `POST /admin/notifications/{id}/retry` *(proposed as `POST /notifications/{id}/retry`)* | Re-queue its `failed`/`dead` email deliveries. Nothing to retry → `409 NOTHING_TO_RETRY`. Audited (`notification.retried`). |
| `GET /admin/events` | Outbox events, filter `status` (default `dead`), `type`. Payload not shown, only type, ids, attempts, last error. |
| `POST /admin/events/{id}/retry` | `dead` → `pending`, `attempts = 0`. Otherwise `409 INVALID_STATE_TRANSITION`. Audited. |
| `POST /admin/announcements` | `{ title (1–120), body (1–2000), audience }` → `202 { id }`. Audited. Rate limited 10/hour per admin. |

**Internal**

| `POST /internal/tick` | Not in the OpenAPI document. `Authorization: Bearer <JOBS_TOKEN>`; constant-time compare; wrong or missing → `404` (like `/metrics`, it does not advertise itself). Runs the jobs in §11 within a 25 s budget and answers `200 { "jobs": { "expire_bookings": 2, "reminders": 5, "events": 7, "deliveries": 9, "retention": 0 } }`. Safe to call twice at once (every job uses SKIP LOCKED or dedupe keys). |

Every new route goes into `scripts/access_matrix.py`, the error codes into `core/error_catalog.py`, and `docs/openapi.json` is regenerated, so the existing contract tests cover them.

## 11. Scheduled work without cron

GitHub Actions (free for a public repo) gets a new workflow `jobs.yml`, `cron: "17 */2 * * *"` (every 2 hours), which calls `POST /internal/tick` with the `JOBS_TOKEN` repository secret, retrying while the server wakes, exactly like `uptime.yml` does. It **replaces `uptime.yml`**: the tick first checks `/ready`, so a broken database still fails the workflow and GitHub still emails Ahmed.

Jobs in the tick, in order:

1. **`expire_bookings`** — the existing `close_unanswered` sweep. In hosting, `BOOKING_EXPIRY_INTERVAL_SECONDS` becomes `0` (the in-process 15-minute loop is off). A 48-hour limit tolerates closing up to 2 hours late; locally the loop still runs.
2. **`reminders`** (marketplace side, `app/integrations`): accepted bookings whose date is tomorrow (UTC) → `TourDateApproaching`; completed bookings older than 3 days with no review → `ReviewReminderDue`. Dedupe keys make repeats harmless; each scan is limited to 500 rows per tick.
3. **`events`** and **`deliveries`** — `worker.drain(remaining budget)`.
4. **`retention`** — delete `processed` outbox events older than 30 days; null `address` on deliveries in a final state for 30 days; delete notifications older than 180 days (cascade). At most 1000 rows per table per tick.

**Cost check:** today ≈ 96 expiry wake-ups a day + 8 uptime checks. After: 12 ticks a day + real traffic. Each wake keeps Neon up ~5 min: 12 × 5 min ≈ 1 h a day ≈ 7.5 CU-hours a month at 0.25 CU, down from ~60. Railway sleeps between ticks when nobody uses the site. GitHub cron can run late by up to ~30 min, and scheduled workflows in a repository with no activity for 60 days are paused by GitHub (the runbook says how to re-enable).

## 12. Extraction path (how this becomes its own service)

Nothing here needs doing now; the design keeps each step small:

1. Move `app/modules/notifications`, `app/contracts` and `app/notification_config` into their own FastAPI app with its own database (Neon allows several projects). The module already has its own tables and no foreign keys to marketplace tables.
2. Replace the in-process subscriber with an HTTP relay: `OutboxRelay` POSTs the same envelope to `POST /events` on the service; the service dedupes on `id` (already its idempotency key).
3. `RecipientDirectory` becomes an HTTP call back to the host, or the host always sends the `recipient` block.
4. The inbox endpoints move as they are; the marketplace frontend points the bell at the service (same JWT if the service trusts the marketplace's signing key, or a token exchange).
5. `app/contracts` becomes a small published package (`tour-contracts`), like Ahmed's `inventory-shared-contracts`.

For another product (hotel, restaurant, e-learning) only `notification_config/` changes: its own events in a contracts package, its own `subscriptions.toml` and templates.

## 13. Delivery order (becomes the plan)

Four phases, one PR each, CI green, Claude merges, then a stop for Ahmed to test.

| Phase | Builds | Ahmed can test |
| --- | --- | --- |
| **N1 — Events and outbox** | `app/contracts`, `event_outbox`, `publish()`, the generic `Worker` with the relay step and a logging subscriber, events from bookings/tours/providers/reviews, admin events API (list, retry), boundary test, JSON Schema export of events, ADR 0008. Emails unchanged. | Do bookings and moderation as usual; `GET /admin/events?status=processed` shows each event once. |
| **N2 — Notifications core** | Tables, templates, subscriptions, ingest, in-app inbox API, worker with retries/backoff/dead-letter, email failover, `/internal/tick` + `jobs.yml`, expiry moved to the tick. **Existing booking emails switch over** and `bookings/emails.py`, `bookings/delivery.py` go away. | Every booking email still arrives; the inbox API lists in-app items; breaking Gmail's key shows failover to Mailjet (or retries + dead if only one provider). |
| **N3 — Preferences, reminders, admin** | Preferences API, daily cap, reminders (`TourDateApproaching`, `ReviewReminderDue`), rules for `BookingCompleted` and `ReviewSubmitted`, announcements, admin deliveries and retry, direct send API, retention job, metrics. | Turn emails off for bookings; get a reminder for tomorrow's tour after a tick; retry a dead delivery as admin. |
| **N4 — Website** | Bell with unread count in the header, dropdown, `/notifications` page, preferences page, admin "Notifications" page (deliveries, dead events, retry, announcement form). | Click through all of it on the live site. |

## 14. Security and privacy

- Inbox and read endpoints filter by `recipient_id = caller`; another person's id is `404`, never `403` (same rule as bookings).
- Payloads, rendered bodies and addresses are personal data: never logged (logs use `mask_email` and ids), never in audit metadata, masked in admin lists, and cut by retention.
- Templates run in Jinja2's sandbox with `StrictUndefined`; variables come from our own events, and the admin direct-send `data` is validated against the template's variables before rendering.
- `/internal/tick` requires `JOBS_TOKEN` (32+ bytes, checked like `PROXY_SECRET`) and is rate-limited to 6 a minute.
- Announcements: admin only, audited, length-limited, plain text, in-app only.
- No new place where a user-typed address receives email.

## 15. Observability

- Logs (structlog): `event_published`, `event_dead`, `notification_created`, `delivery_sent`, `delivery_failed`, `delivery_dead`, `email_provider_skipped` (breaker/quota), with ids, type, channel, provider, attempt, error code.
- Prometheus (added to the existing `Metrics` registry): `notifications_deliveries_total{channel,provider,outcome}`, `outbox_events_total{type,outcome}`, `notifications_queue_depth{status}` and `outbox_oldest_pending_seconds` (gauges set at the end of every drain).
- `GET /admin/notifications?status=dead` and `GET /admin/events?status=dead` are the dead-letter views.

## 16. Testing strategy

TDD per task, as in the earlier phases; Postgres 17 (local port 5433, CI service container).

- **Unit:** backoff table and jitter bounds; `classify()` over every known error; template rendering of every template with sample data, `StrictUndefined` failures, locale fallback; subscription loading and validation; actor-skip rule; preference resolution.
- **Integration:** publish rolls back with its transaction; relay exactly-once with two concurrent relays; a failing subscriber dead-letters after 5 tries without blocking others; ingest idempotency (same event twice → one notification); delivery claims by two concurrent workers never overlap; expired lease is reclaimed; failover Gmail → Mailjet with `httpx.MockTransport`; all-quota → deferred to midnight without spending attempts; permanent → dead at once; preferences and daily cap → `skipped`; inbox pagination, unread count, mark read/all, foreign id 404; tick auth and idempotency; retention limits.
- **Contract:** boundary imports; event JSON Schemas in `docs/events/` are current; OpenAPI current; error catalog; access matrix.
- **Existing tests** that read the `outbox` email fixture call a new `drain` helper first; their assertions about who gets which email stay the same (that is the proof nothing regressed).
- **Frontend:** Vitest + MSW for the bell, inbox, preferences and admin page; one Playwright journey: accept a booking as provider → traveler sees the bell count.

## 17. Configuration (new settings)

| Variable | Default | Hosted |
| --- | --- | --- |
| `NOTIFICATIONS_WORKER` | `inline` | `inline` (`off` in tests) |
| `EMAIL_PROVIDERS` | `gmail_script,mailjet` | same; providers without settings are left out |
| `JOBS_TOKEN` | unset (tick answers 404) | secret, also a GitHub repository secret |
| `SITE_URL` | `http://localhost:5173` | `https://tour-packages.ara4eed21.workers.dev` |
| `NOTIFICATION_EMAIL_DAILY_CAP` | `50` | `50` |
| `BOOKING_EXPIRY_INTERVAL_SECONDS` | `300` | **`0`** (expiry runs in the tick) |

## 18. Decisions made for this design

1. **Failover order Gmail script → Mailjet** (as agreed in chat). Today's code prefers Mailjet when both are set; this flips it, and it is one setting.
2. **Uptime check folded into a 2-hourly tick**, and **booking expiry moved from a 15-minute loop to that tick**, to keep the free database within its hours. Expiry can be up to ~2 h later than 48 h.
3. **Admin endpoints under `/admin/...`** instead of `POST /notifications` and `POST /notifications/{id}/retry` as proposed, to match the existing API.
4. **Announcements are in-app only**, because one announcement to everyone would use the whole day's Gmail quota.
5. **New provider email when a traveler cancels**, which falls out of the "don't tell the actor" rule.
6. **Templates are files in the repo**, not editable from the admin site.
7. **Password reset and error alerts stay on the direct path** (with failover) so reset codes are never stored.
8. **One new dependency:** `jinja2`.

## 19. Left to the builder

Exact wording of the 13 templates (following the current emails' tone); index names; how the admin page lays out attempts; metric bucket choices; the sample-data file's contents.
