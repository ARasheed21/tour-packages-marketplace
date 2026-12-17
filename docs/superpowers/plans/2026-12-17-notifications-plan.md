# Notification Service Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The marketplace publishes domain events through a transactional outbox, and a self-contained notifications module turns them into in-app and email notifications with retries, failover, preferences and admin visibility, plus a bell in the website.

**Architecture:** Events are rows in `event_outbox`, written in the same transaction as the change. A generic in-process `Worker` runs steps: the outbox relay (calls the notifications consumer) and the delivery step (claims email deliveries with `FOR UPDATE SKIP LOCKED`, sends through Gmail script → Mailjet, records attempts, backs off, dead-letters). The worker wakes after commits and on a 2-hourly GitHub Actions tick, and never polls while idle. The notifications module imports only `app.core` and `app.contracts`.

**Tech Stack:** As the backend and frontend plans. New backend dependency: `jinja2>=3.1` (sandboxed templates). No new frontend dependency.

**Spec:** `docs/superpowers/specs/2026-12-17-notification-service-design.md` (cited as D§n). Earlier rules: `docs/superpowers/specs/2026-12-11-backend-mvp-design.md`, ADRs 0001–0007.

## Global Constraints

- All earlier Global Constraints still apply (layers, error envelope, `RequestModel`, keyset pagination, UTC, USD, lock order provider → tour → tour date → booking).
- Free hosting with no card: no broker, no new always-on service. The worker must do **no database I/O while nothing is due within 15 minutes** (D§9.5).
- `app/modules/notifications/**` imports only `app.core.*`, `app.contracts.*` and itself. `app/contracts/**` imports nothing from `app.*`. Enforced by `tests/contract/test_boundaries.py` from Task N1.1.
- An event is published in the same transaction as its change, before the commit, never after.
- Emails go only to an account's email (`users.email`), never to a booking's `contact_email`.
- No address, body, note, reason or payload in logs, audit metadata or error messages. Logs use `mask_email` and ids.
- Retry: `MAX_ATTEMPTS = 6`; `delay(n) = min(60 s × 4^(n−1), 6 h) × uniform(0.8, 1.2)`; outbox events: `MAX_EVENT_ATTEMPTS = 5`, same delay function.
- Lease: 2 minutes. Claim batch: 20 deliveries, 50 events. Breaker: 3 transient failures in a row → skip provider 5 minutes. Quota → skip provider until next 00:00 UTC.
- Daily email cap per address: `NOTIFICATION_EMAIL_DAILY_CAP` = 50 per UTC day.
- Tick budget 25 s; each reminder scan ≤ 500 rows; each retention delete ≤ 1000 rows per table.
- One PR per phase (N1–N4), branch `feat/notifications-nX`, CI green, Claude merges, then **stop for Ahmed to test**.
- Every new route: in `scripts/access_matrix.py`, error codes in `core/error_catalog.py`, `docs/openapi.json` regenerated (`scripts/export_openapi.py`), `docs/authorization-matrix.md` and `docs/error-catalog.md` regenerated (`scripts/export_docs.py`). Every new table: in `delete_everything` (`tests/conftest.py`), child tables first.

## Review Focus

1. **A worker dies between the provider accepting an email and the result being saved, or two workers run at once** (tick + in-process worker): no delivery is held by two workers; an expired lease is reclaimed exactly once. Task N2.6.
2. **The change rolls back after `publish()`** (e.g. `INSUFFICIENT_CAPACITY` raised later in the same request, or a commit failure): no event row, no notification. Task N1.2, and each publishing call site in N1.4.
3. **Both email providers out of quota on a busy day:** deliveries are deferred to next 00:00 UTC without spending attempts, and nothing goes dead because of quota. Task N2.6.
4. **A template variable missing from an event** (a contract change someone forgot): the event retries and goes `dead` with `TemplateError: <template>.<part>`, other events keep flowing, no half-filled email goes out. Tasks N2.2, N2.4.
5. **The suspended-traveler path** (`users/router.py` suspend → their pending bookings cancelled with actor = admin): today only the provider is emailed. Keep that: `BookingCancelled` with `cancelled_by = "system"` from that path, and the traveler rule skips `cancelled_by == "system"` (`unless` field on the rule, Task N2.3). Test in N2.7.

---

## File Structure

```text
backend/app/contracts/__init__.py
backend/app/contracts/events.py              Envelope, Recipient, BookingSummary, 13 event data models, EVENT_TYPES
backend/app/contracts/notifications.py       Channel, Category, Priority, NotificationRequest, RecipientContact
backend/app/core/outbox.py                   OutboxEvent model, publish(), install_wakeup(), OutboxRelay (a Step)
backend/app/core/worker.py                   Step, StepResult, Worker, backoff_delay()
backend/app/core/jobs.py                     Job, run_jobs(budget)
backend/app/core/email.py                    + classify(), FailoverEmailSender, ProviderHealth
backend/app/modules/events_admin/            router.py, service.py, schemas.py   (GET/POST /admin/events)
backend/app/modules/notifications/
  models.py  repository.py  service.py  schemas.py  router.py
  templates.py  subscriptions.py  preferences.py  ports.py  consumer.py  delivery.py  retention.py
  channels/__init__.py  channels/email.py
backend/app/notification_config/subscriptions.toml
backend/app/notification_config/templates/*.en.toml
backend/app/integrations/__init__.py
backend/app/integrations/notifications.py    UserDirectory, AnnouncementFanout, reminder scans
backend/app/modules/{bookings,tours,providers,reviews}/events.py   event builders
backend/app/modules/announcements/           models.py, router.py, service.py, schemas.py
backend/app/modules/jobs/router.py           POST /internal/tick
backend/app/worker.py                        python -m app.worker (separate process option)
backend/migrations/versions/0008_event_outbox.py
backend/migrations/versions/0009_notifications.py
backend/migrations/versions/0010_announcements.py
backend/scripts/export_events.py             docs/events/*.schema.json
backend/tests/fixtures/notification_samples.toml
docs/adr/0008-outbox-and-notifications.md
docs/events/README.md + *.schema.json
.github/workflows/jobs.yml                   replaces uptime.yml
frontend/src/features/notifications/         api.ts, NotificationBell.tsx, NotificationsPage.tsx, PreferencesPage.tsx, tests
frontend/src/features/admin/notifications/   NotificationsAdminPage.tsx, tests
```

Removed in N2: `backend/app/modules/bookings/emails.py`, `backend/app/modules/bookings/delivery.py`, `closing.tell_travelers`, `.github/workflows/uptime.yml`.

---

# Phase N1 — Events and outbox (PR 1)

### Task N1.1: Event contracts, JSON Schema export, boundary test

**Files:** create `app/contracts/{__init__,events,notifications}.py`, `scripts/export_events.py`, `docs/events/README.md`, `docs/events/*.schema.json`. Tests: `tests/unit/test_contracts.py`, `tests/contract/test_events_current.py`, `tests/contract/test_boundaries.py`.

**Interfaces (produces):**
- `class Recipient(BaseModel)`: `user_id: UUID, email: EmailStr, name: str, locale: str = "en"`.
- `class BookingSummary(BaseModel)`: `booking_id, tour_id: UUID, tour_title: str, tour_date: date, travelers: int, total_price: Decimal` (serialised as string).
- One `BaseModel` per event in D§7.2, named `<Event>Data` (e.g. `BookingAcceptedData(booking: BookingSummary, note: str | None, traveler: Recipient, provider: Recipient)`). `BookingRejectedData.cause: Literal["provider","no_answer","provider_unavailable"]`; `BookingCancelledData.cancelled_by: Literal["traveler","provider","admin","system"]`.
- `class Envelope(BaseModel)`: `id: UUID, type: str, version: int = 1, source: str = "tour-marketplace", occurred_at: datetime, actor_id: UUID | None, correlation_id: str | None, dedupe_key: str | None, data: dict[str, Any]`.
- `EVENT_TYPES: dict[str, type[BaseModel]]` (type name → data model) and `def parse_data(envelope: Envelope) -> BaseModel` (raises `UnknownEvent` for an unknown type/version).
- `contracts/notifications.py`: `Channel(StrEnum)` email, in_app, sms, push; `Category(StrEnum)` account, bookings, tours, reviews, reminders, announcements; `Priority(IntEnum)` high=0, normal=1, low=2; `RecipientContact(user_id: str, email: str | None, name: str, locale: str = "en")`; `NotificationRequest(recipient_id: str, type: str, data: dict[str, Any], channel: Channel | None = None, recipient: RecipientContact | None = None, idempotency_key: str, source_event_id: UUID | None = None, request_hash: str | None = None)`.

- [ ] **Step 1: Failing tests:** every model in `EVENT_TYPES` round-trips through JSON; `total_price` serialises as `"150.00"`; `parse_data` on `type="Nope"` raises `UnknownEvent`; `docs/events/<Type>.schema.json` equals `export_events.render()` for every type (same pattern as `test_openapi_current.py`); boundary test: walk `app/contracts` and `app/modules/notifications` with `ast`, collect `import`/`from` targets, assert none starts with `app.modules.` (except `app.modules.notifications`) or `app.integrations`, and nothing in `app/contracts` starts with `app.`.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement; run `python scripts/export_events.py` to write the schemas.
- [ ] **Step 4:** `uv run pytest tests/unit/test_contracts.py tests/contract -q`, `uv run mypy`, `uv run ruff check`; expect PASS.
- [ ] **Step 5: Commit:** `feat: add event contracts`

### Task N1.2: Outbox table and publish()

**Files:** create `app/core/outbox.py` (model + publish + wake-up), `migrations/versions/0008_event_outbox.py`; modify `app/models_registry.py`, `tests/conftest.py` (`delete_everything`), `app/main.py` (install wake-up). Tests: `tests/integration/test_outbox.py`.

**Interfaces (produces):**
- `class OutboxStatus(StrEnum)`: pending, processed, dead. `class OutboxEvent(Base)`, table `event_outbox`, columns exactly D§7.3; partial index `ix_event_outbox_pending` on `available_at` where `status='pending'`; unique `dedupe_key`.
- `async def publish(session: AsyncSession, data: BaseModel, *, actor_id: UUID | None, dedupe_key: str | None = None) -> UUID | None` — type name looked up from `EVENT_TYPES` by the data model's class; `correlation_id` from `structlog.contextvars` `request_id`; `INSERT ... ON CONFLICT (dedupe_key) DO NOTHING RETURNING id` (returns `None` on a duplicate); sets `session.info["published"] = True`. Does not commit.
- `def install_wakeup(wakeup: asyncio.Event) -> None` — one `sqlalchemy.event.listen(Session, "after_commit", ...)` that sets `wakeup` and clears the flag when `session.info.get("published")`; idempotent if called twice. `create_app` creates `app.state.notification_wakeup = asyncio.Event()` and calls it.

- [ ] **Step 1: Failing tests:** publish + commit → one `pending` row whose `payload` validates as `Envelope`, `actor_id` and `correlation_id` set inside a request (use the echo-route fixture pattern); publish + rollback → no row; two publishes with the same `dedupe_key` → one row, second returns `None`; wake-up event is set after a commit that published and **not** after a commit that didn't; `alembic check` clean.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS (+ `alembic upgrade head` / `downgrade -1` / `upgrade head`).
- [ ] **Step 5: Commit:** `feat: add transactional outbox`

### Task N1.3: Generic worker and the outbox relay

**Files:** create `app/core/worker.py`; add `OutboxRelay` to `app/core/outbox.py`; create `app/worker.py`; modify `app/main.py` (lifespan), `app/core/config.py` (`notifications_worker: Literal["inline","off"] = "inline"`), `tests/conftest.py` (test settings use `off`; new fixture `drain`). Tests: `tests/unit/test_backoff.py`, `tests/integration/test_worker.py`, `tests/integration/test_relay.py`.

**Interfaces (produces):**
- `def backoff_delay(attempt: int, rng: Callable[[], float] = random.random) -> timedelta` — the Global Constraints formula.
- `@dataclass StepResult(done: int, next_due: datetime | None)`; `class Step(Protocol)`: `name: str`, `async def run(self, sessions: Sessions) -> StepResult`.
- `class Worker(sessions, steps, *, clock=utc_now, sleep=asyncio.sleep)`: `run_once() -> dict[str,int]`, `drain(budget_seconds: float) -> dict[str,int]`, `run_forever(wakeup: asyncio.Event) -> None` with the rules of D§9.5 (`IDLE_HORIZON = 15 min`, `ERROR_PAUSE = 30 s`, `MAX_ERRORS_IN_A_ROW = 5`).
- `Subscriber = Callable[[AsyncSession, Envelope], Awaitable[None]]`; `class OutboxRelay(Step)` with `subscribe(event_type: str, fn: Subscriber)` and `run()` per D§7.4 (one transaction, SAVEPOINT per event, `MAX_EVENT_ATTEMPTS = 5`); `next_due` = earliest `available_at` of a pending event.
- `app.state.worker: Worker` built in `create_app`; lifespan starts `run_forever` when `notifications_worker == "inline"`. N1 registers one subscriber, `log_event` (logs `event_received` with id and type).
- Test fixture `drain(app) -> dict[str,int]` = `await app.state.worker.drain(10)`.
- `python -m app.worker` builds the app's worker and runs it with a 60 s poll in place of the wake-up.

- [ ] **Step 1: Failing tests:** `backoff_delay(1..6)` with `rng` fixed at 0 and 1 gives 48 s/72 s, 192/288 s, … capped at 6 h ± 20 %; relay marks an event `processed` after its subscribers ran; a subscriber that raises → `attempts=1`, `available_at ≈ now+backoff`, other events in the batch processed; 5 failures → `dead`, `last_error` holds only the exception class and message; two relays running at once on 40 events → each event's subscriber called exactly once (counter table); `run_forever` with nothing due performs zero queries while waiting (wrap the sessionmaker in a counter, fake clock, assert 0 sessions opened after the first drain until `wakeup.set()`); with an event due in 5 min it sleeps ~5 min (fake `sleep` records the duration) and then runs; a DB error triggers the 30 s pause, and after 5 in a row it waits for the wake-up.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS.
- [ ] **Step 5: Commit:** `feat: add background worker and outbox relay`

### Task N1.4: Publish events from the marketplace

**Files:** create `app/modules/{bookings,tours,providers,reviews}/events.py`; modify `bookings/service.py` (`create`), `bookings/workflow.py` (`apply_action`, `reject_pending_of_provider`), `users/admin.py` or wherever the suspended traveler's bookings are cancelled (pass `cancelled_by="system"`), `tours/moderation.py` (`approve`, `act` for reject), `providers/service.py` (`approve`, `reject`), `reviews/service.py` (`create`). Tests: `tests/integration/test_published_events.py`.

**Interfaces (produces):**
- `bookings/events.py`: `async def booking_summary(session, booking) -> BookingSummary`, `async def parties(session, booking) -> tuple[Recipient, Recipient]` (traveler, provider; the provider's `users.email`, never `contact_email`), and `async def publish_booking_change(session, booking, target: BookingStatus, *, actor_id, cause=None, cancelled_by=None) -> None` that picks the event type from `target`.
- `apply_action(...)` gains keyword `cancelled_by: Literal[...] | None = None` (default derived: actor is traveler → `"traveler"`, provider → `"provider"`, admin → `"admin"`, `actor_id is None` → `"system"`) and publishes after the audit row. `expire` publishes `BookingRejected(cause="no_answer")`; `reject_pending_of_provider` publishes `BookingRejected(cause="provider_unavailable")`.
- `BookingService.create` publishes `BookingCreated` only for a new booking (not on idempotent replay).

- [ ] **Step 1: Failing tests** (one per row of D§7.2 that N1 covers, asserting type, `actor_id`, recipients' emails and the key data fields): create → `BookingCreated` once, replay with the same `Idempotency-Key` → still one; accept / reject / traveler cancel / admin cancel / complete / expiry sweep / provider suspension / traveler suspension (`cancelled_by == "system"`); tour approve / reject; provider approve / reject; review create → `ReviewSubmitted`; a booking whose `contact_email` differs from the account email → the event holds the account email; an action that fails after `publish` (e.g. `CANCELLATION_WINDOW_CLOSED` raised from `_check_dates` — publish must come after it) → no event.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** full backend suite PASS (emails still go the old way).
- [ ] **Step 5: Commit:** `feat: publish marketplace events`

### Task N1.5: Admin events API, docs, ADR

**Files:** create `app/modules/events_admin/{router,service,schemas}.py`; modify `app/main.py`, `scripts/access_matrix.py`, `app/core/error_catalog.py` (none new: reuses `INVALID_STATE_TRANSITION`, `NOT_FOUND`), `docs/openapi.json`, `docs/authorization-matrix.md`, `docs/adr/0008-outbox-and-notifications.md`, `docs/adr/README.md`, `frontend/src/api/schema.d.ts` (`npm run api:types`). Tests: `tests/integration/test_events_admin.py`.

**Interfaces (produces):** `GET /api/v1/admin/events?status=dead|pending|processed&type=&cursor=&limit=` → `AdminPage[AdminEventOut(id, type, version, status, attempts, last_error, created_at, processed_at, actor_id)]` (no payload); `POST /api/v1/admin/events/{id}/retry` → `AdminEventOut`, only from `dead` (else `409 INVALID_STATE_TRANSITION`), audited as `event.retried`.

- [ ] **Step 1: Failing tests:** filters and paging; payload absent from the JSON; retry dead → `pending`, `attempts=0`, audit row; retry processed → 409; non-admins per access matrix.
- [ ] **Step 2–4:** FAIL → implement → PASS, including `tests/contract` and `npm run api:check` in `frontend/`.
- [ ] **Step 5: Commit:** `feat: admin view of events`. Open PR "Notifications N1: events and outbox", merge when green, **stop for Ahmed**.

---

# Phase N2 — Notifications core (PR 2)

### Task N2.1: Notification tables

**Files:** create `app/modules/notifications/models.py`, `migrations/versions/0009_notifications.py`; modify `models_registry.py`, `tests/conftest.py`. Tests: `tests/integration/test_notification_models.py`.

**Interfaces (produces):** `Notification`, `NotificationDelivery`, `NotificationAttempt`, `NotificationPreference` exactly as D§8.1, with enums `DeliveryStatus(pending, sending, sent, failed, dead, skipped)`, `AttemptOutcome(sent, transient, permanent, quota)`, and the indexes named there. Enums for `Channel`, `Category`, `Priority` come from `app.contracts.notifications`.

- [ ] **Step 1: Failing tests:** unique `idempotency_key`; unique `(notification_id, channel)`; deleting a notification cascades deliveries and attempts; `alembic check` clean; downgrade/upgrade.
- [ ] **Steps 2–4**, **Step 5: Commit:** `feat: add notification tables`

### Task N2.2: Templates

**Files:** add `jinja2` to `pyproject.toml` (`uv add jinja2`); create `app/modules/notifications/templates.py`, `app/notification_config/templates/` with `booking_created`, `booking_accepted`, `booking_rejected`, `booking_cancelled`, `provider_approved`, `provider_rejected`, `tour_approved`, `tour_rejected` (`.en.toml`), `tests/fixtures/notification_samples.toml`. Tests: `tests/unit/test_templates.py`.

**Interfaces (produces):**
- `@dataclass(frozen=True) Rendered(title: str, body: str, link: str | None, subject: str | None, email_body: str | None)`.
- `class TemplateRegistry`: `@classmethod load(directory: Path) -> TemplateRegistry` (compiles all; raises `TemplateConfigError` naming the file), `get(type: str, locale: str) -> Template` (falls back to `en`, raises `UnknownTemplate`), `variables(type) -> frozenset[str]` (via `jinja2.meta.find_undeclared_variables`), `render(type, locale, context: Mapping[str, Any]) -> Rendered` (raises `TemplateError` with `"<type>.<part>"`).
- `Template` fields: `type, category: Category, channels: tuple[Channel, ...], in_app: {title, body, link}, email: {subject, body} | None`.
- Filters `date` → `"17 December 2026"`, `money` → `"USD 150.00"`.

Wording: carry the current subjects and bodies from `bookings/emails.py` (e.g. "Your booking request was accepted", "New booking request", "A booking was cancelled", "The places are free again."); `booking_rejected` words the three `cause`s; `booking_cancelled` words `cancelled_by` for the reader (traveler: "Our team cancelled your booking" when admin; provider: "A booking of your tour was cancelled" + "The places are free again."). Provider-facing booking texts never include traveler contact details.

- [ ] **Step 1: Failing tests:** every template renders with its sample data, in-app and email; missing variable → `TemplateError("booking_accepted.email.body")`; `{{ ''.__class__ }}`-style access raises `SecurityError`; unknown locale falls back to `en`; a broken template file fails `load` with the file name; `variables("booking_accepted")` contains `tour_title`, `note`.
- [ ] **Steps 2–4**, **Step 5: Commit:** `feat: notification templates`

### Task N2.3: Subscriptions

**Files:** create `app/modules/notifications/subscriptions.py`, `app/notification_config/subscriptions.toml`. Tests: `tests/unit/test_subscriptions.py`.

**Interfaces (produces):**
- `@dataclass(frozen=True) Rule(event: str, template: str, recipient: str, channels: tuple[Channel, ...] | None, unless: dict[str, list[str]] | None)` — `unless = { cancelled_by = ["system"] }` skips the rule when the data field has one of those values.
- `class Subscriptions`: `load(path, registry: TemplateRegistry, event_types: Mapping[str, type[BaseModel]]) -> Subscriptions` (validates event, template and that `recipient` is a `Recipient` field of the event's data model), `requests_for(envelope: Envelope) -> list[NotificationRequest]` — applies the actor rule (skip recipient whose `user_id == actor_id`) and `unless`; `idempotency_key = f"evt:{envelope.id}:{rule.template}:{recipient.user_id}"`; `data` = event data flattened (booking summary fields at top level) + `event_type`.
- N2 rules: `ProviderApproved/Rejected → provider`, `TourApproved/Rejected → provider`, `BookingCreated → provider`, `BookingAccepted → traveler`, `BookingRejected → traveler`, `BookingCancelled → provider` and `→ traveler (unless cancelled_by = system)`.

- [ ] **Step 1: Failing tests:** traveler cancels → only provider request; admin cancels → both; provider rejects → traveler only; expiry (actor `None`) → traveler; system cancel → provider only; unknown template / bad recipient field in a TOML fixture → load error naming the rule.
- [ ] **Steps 2–4**, **Step 5: Commit:** `feat: event subscriptions`

### Task N2.4: Ingest, consumer, recipient directory

**Files:** create `notifications/{ports,service,repository,consumer,preferences}.py`, `app/integrations/{__init__,notifications}.py`; modify `app/main.py` (build registry, subscriptions, service; `relay.subscribe` for every type in subscriptions; remove `log_event` subscriber). Tests: `tests/integration/test_ingest.py`.

**Interfaces (produces):**
- `class RecipientDirectory(Protocol)`: `async def resolve(self, session, recipient_id: str) -> RecipientContact | None`. `UserDirectory` in `app/integrations/notifications.py` (account email, name; suspended → `None`).
- `preferences.py`: `DEFAULT_EMAIL: dict[Category, bool]`, `LOCKED: frozenset[Category] = {account}`, `EMAIL_ALLOWED: frozenset[Category]` (all but announcements). N2 uses defaults only; N3 adds stored preferences.
- `class NotificationService(session, registry, directory, settings)`: `async def ingest(self, request: NotificationRequest) -> IngestResult(notification_id: UUID, created: bool, deliveries: list[tuple[Channel, DeliveryStatus]])` per D§8.5. Raises `UnknownTemplate`, `TemplateError`, `RecipientNotFound`, `IdempotencyConflict`.
- `consumer.py`: `def make_consumer(subscriptions, service_factory) -> Subscriber` — calls `ingest` for each request in the relay's session.

- [ ] **Step 1: Failing tests:** publishing `BookingAccepted` then `drain` → one notification (in-app `sent`, email `pending` with the account address and rendered subject); draining again or re-publishing the same envelope id → still one; announcement-category template → no email delivery; recipient with no email → email `skipped/no_address`; template error → event `dead` after 5 drains with `last_error` starting `TemplateError`; a second event in the same batch is still processed.
- [ ] **Steps 2–4**, **Step 5: Commit:** `feat: turn events into notifications`

### Task N2.5: Email failover

**Files:** modify `app/core/email.py`, `app/core/config.py` (`email_providers: list[Literal["gmail_script","mailjet"]] = ["gmail_script","mailjet"]`), `app/main.py`. Tests: `tests/unit/test_email.py` (extend), `tests/unit/test_email_failover.py`.

**Interfaces (produces):**
- `class Outcome(StrEnum)`: sent, transient, permanent, quota. `def classify(exc: Exception) -> Outcome` — table: `EmailRefusedError` code `daily_limit` → quota; `bad_address` → permanent; `wrong_key`, `no_script`, `script_failed` → transient; Mailjet status 429 → quota; 401/403 → transient (breaker opens); other 4xx → permanent; 5xx → transient; `httpx.TimeoutException`, `httpx.TransportError` → transient; anything else → transient.
- `class ProviderHealth(clock)`: `available(name) -> bool`, `record(name, outcome)` (breaker 3 → 5 min; quota → next 00:00 UTC), `next_available_at() -> datetime | None`.
- `@dataclass ProviderTry(provider: str, outcome: Outcome, error_code: str | None, started_at, finished_at, message_id: str | None)`.
- `class FailoverEmailSender(senders: list[tuple[str, EmailSender]], health: ProviderHealth)`: `async def deliver(to, subject, body, *, custom_id: str | None = None) -> list[ProviderTry]` (stops at the first `sent` or `permanent`); `async def send(to, subject, body) -> None` (raises the last error if nothing was sent — keeps `send_quietly` working).
- `create_email_sender(settings) -> FailoverEmailSender` with providers in `settings.email_providers` order, each only if configured; none → `[("log", LoggingEmailSender())]`. `MailjetEmailSender.send` gains `custom_id` and returns Mailjet's `MessageID`.

- [ ] **Step 1: Failing tests:** classification table (one parametrised case per row); Gmail `daily_limit` → Mailjet tried, sent, two tries recorded; Gmail `bad_address` → Mailjet not tried; 3 transient Gmail failures → 4th call skips Gmail; after 5 min (fake clock) Gmail is tried again; quota skip lasts until 00:00 UTC; Mailjet-only config works; no config → `log` provider; password reset still sends through `send_quietly`.
- [ ] **Steps 2–4**, **Step 5: Commit:** `feat: email provider failover`

### Task N2.6: Delivery step

**Files:** create `notifications/delivery.py`, `notifications/channels/{__init__,email}.py`; modify `app/main.py` (add `DeliveryStep` to the worker), `app/core/metrics.py` (counter `notifications_deliveries_total{channel,provider,outcome}`). Tests: `tests/integration/test_delivery.py`, `tests/integration/test_delivery_races.py`.

**Interfaces (produces):**
- `class DeliveryStep(Step)`: `name = "deliveries"`; `__init__(sender: FailoverEmailSender, health: ProviderHealth, clock=utc_now, rng=random.random)`; `run()` = claim (D§9.1 SQL via SQLAlchemy `with_for_update(skip_locked=True)`), commit, send each, record (guarded update `WHERE status='sending' AND attempts=:n`), commit; `next_due` = earliest due delivery.
- `def next_state(attempts: int, tries: list[ProviderTry], now: datetime, health: ProviderHealth, rng) -> tuple[DeliveryStatus, datetime | None, int]` (status, next_attempt_at, attempts to store) — pure; covers sent / transient (`backoff_delay`) / permanent / all-quota (pending, next 00:00 UTC + `rng()*10 min`, attempts − 1) / `attempts == MAX_ATTEMPTS` → dead.

- [ ] **Step 1: Failing tests:** `next_state` table; end to end with `httpx.MockTransport`: sent → `sent`, `provider`, `sent_at`, one attempt row; transient ×6 → `dead` with 6 attempts (advance fake clock past each `next_attempt_at`); permanent → `dead` after 1; all quota → `pending`, next midnight, `attempts` unchanged; lease expiry: set a delivery to `sending` with `lease_until` in the past → reclaimed and sent once; two `DeliveryStep.run()` concurrently on 30 deliveries → each sent exactly once (count `MockTransport` calls); a stale worker's result write after its lease was taken over changes nothing; the attempts table holds no address or body.
- [ ] **Steps 2–4**, **Step 5: Commit:** `feat: deliver emails with retries and dead-letter`

### Task N2.7: Switch the existing emails over

**Files:** modify `bookings/router.py`, `users/router.py`, `providers/router.py` (drop `BookingEmailsDep` and `write_later`), `bookings/closing.py` (drop `tell_travelers`; `run_expiry_loop(sessions, interval)`), `app/main.py`, `core/rate_limit.py` (drop `BOOKING_EMAILS`); delete `bookings/emails.py`, `bookings/delivery.py`; modify every test that reads the `outbox` email fixture to `await drain(app)` first (`test_booking_workflow.py`, `test_closing_emails.py`, `test_booking_expiry.py`, `test_bookings.py`, `test_suspension_race.py`, `test_admin_providers.py`, `test_admin_users.py` — find them with `grep -rln "outbox" tests`). `FakeEmailSender` is wrapped by `FailoverEmailSender` as provider `"fake"`.

- [ ] **Step 1:** Change the tests first (drain before asserting) and add: traveler cancels a pending booking → **provider** gets "A booking was cancelled" (new); suspending a traveler → provider emailed, traveler not; email subjects/recipients for every existing case unchanged. Run; the new provider-cancel test FAILS.
- [ ] **Step 2:** Remove the old paths; run the whole backend suite; PASS. `grep -rn "send_later\|write_later\|BookingEmails" app` → nothing.
- [ ] **Step 3: Commit:** `refactor: booking emails go through notifications`

### Task N2.8: In-app inbox API

**Files:** create `notifications/{router,schemas}.py` (user router); modify `notifications/repository.py`, `app/main.py`, `scripts/access_matrix.py`, docs, `frontend/src/api/schema.d.ts`. Tests: `tests/integration/test_inbox.py`.

**Interfaces (produces):** D§10 user table: `GET /notifications` (`Page[NotificationOut]`, newest first, keyset on `(created_at, id)`, `unread=true` filter), `GET /notifications/unread-count` → `UnreadCount(count: int)`, `POST /notifications/{id}/read` → 204, `POST /notifications/read-all` → 204. `recipient_id = str(user.id)`.

- [ ] **Step 1: Failing tests:** lists only own in-app notifications; paging stable while new ones arrive; unread filter and count; read is idempotent and sets `read_at` once; foreign id → 404; read-all touches only own; anonymous → 401; suspended account → 403 (access matrix).
- [ ] **Steps 2–4**, **Step 5: Commit:** `feat: in-app inbox API`

### Task N2.9: The tick

**Files:** create `app/core/jobs.py`, `app/modules/jobs/router.py`, `.github/workflows/jobs.yml`; delete `.github/workflows/uptime.yml`; modify `app/core/config.py` (`jobs_token: SecretStr | None`, ≥ 32 bytes; `site_url: str = "http://localhost:5173"`), `core/rate_limit.py` (`TICK = parse("6/minute")`), `app/main.py`, `docs/runbooks/deploy.md` (new variables, `BOOKING_EXPIRY_INTERVAL_SECONDS=0`, GitHub secret `JOBS_TOKEN`, re-enabling a paused schedule), `docs/runbooks/incidents.md` (dead deliveries/events). Tests: `tests/integration/test_tick.py`.

**Interfaces (produces):**
- `@dataclass Job(name: str, run: Callable[[float], Awaitable[int]])` (argument = seconds left); `async def run_jobs(jobs, budget_seconds=25) -> dict[str, int]` (a failing job is logged and reported as `-1`; later jobs still run while budget remains).
- `POST /internal/tick` (`include_in_schema=False`): bearer `JOBS_TOKEN`, `secrets.compare_digest`, missing/wrong/unset → 404; jobs `expire_bookings` (`close_unanswered`), `events`+`deliveries` (`worker.drain(left)`); N3 adds `reminders`, `retention`.
- `jobs.yml`: `cron: "17 */2 * * *"` + `workflow_dispatch`; step 1 `curl --fail ... /ready` with the retries from `uptime.yml`; step 2 `curl --fail -X POST -H "Authorization: Bearer ${{ secrets.JOBS_TOKEN }}" .../internal/tick`; `permissions: {}`.

- [ ] **Step 1: Failing tests:** wrong/missing token → 404, no work done; with token → expires an overdue request and its traveler's email is `sent` in the same call; two ticks at once → each booking expired once, each email sent once; a job that raises doesn't stop the others; 7th call in a minute → 429.
- [ ] **Steps 2–4**, **Step 5: Commit:** `feat: scheduled tick for background jobs`. Open PR "Notifications N2: core", merge when green. **Before Ahmed's test**, tell him to set in Railway `JOBS_TOKEN`, `SITE_URL`, `BOOKING_EXPIRY_INTERVAL_SECONDS=0` (and `EMAIL_PROVIDERS` if he wants another order), and add the `JOBS_TOKEN` repository secret on GitHub. **Stop for Ahmed.**

---

# Phase N3 — Preferences, reminders, admin (PR 3)

### Task N3.1: Preferences and the daily cap

**Files:** modify `notifications/{preferences,service,repository,router,schemas}.py`, `app/core/config.py` (`notification_email_daily_cap: int = 50`), access matrix, error catalog (`422 PREFERENCE_LOCKED`), docs. Tests: `tests/integration/test_preferences.py`.

**Interfaces (produces):** `GET /me/notification-preferences` → `Preferences(items: list[PreferenceOut(category, email: bool, locked: bool)])` in `Category` order, excluding `announcements`; `PUT` with `PreferencesUpdate(items: list[PreferenceIn(category, email)])` (unknown category → 422 by schema; locked → `422 PREFERENCE_LOCKED`; announcements email true → 422 `PREFERENCE_LOCKED`). Ingest: email off → `skipped/preference_off`; `≥ NOTIFICATION_EMAIL_DAILY_CAP` emails to that address since 00:00 UTC → `skipped/daily_cap`.

- [ ] **Step 1: Failing tests:** defaults; turn bookings email off → next `BookingAccepted` gives in-app `sent`, email `skipped/preference_off`; account locked; 51st email of the day to one address → `skipped/daily_cap`, in-app still created; preferences are per user.
- [ ] **Steps 2–4**, **Step 5: Commit:** `feat: notification preferences`

### Task N3.2: Completion, review and reminder notifications

**Files:** templates `booking_completed`, `review_submitted`, `tour_date_approaching`, `review_reminder`; rules in `subscriptions.toml` (`BookingCompleted → traveler`, `ReviewSubmitted → provider`, `TourDateApproaching → traveler` and `→ provider (channels = ["in_app"])`, `ReviewReminderDue → traveler`); `app/integrations/notifications.py` (`async def scan_reminders(sessions, now, limit=500) -> int`); tick job `reminders`. Tests: `tests/integration/test_reminders.py`.

**Interfaces (produces):** `scan_reminders` publishes `TourDateApproaching` (dedupe `TourDateApproaching:<booking_id>`) for accepted bookings with `tour_date == today + 1` (UTC) and `ReviewReminderDue` (dedupe `ReviewReminderDue:<booking_id>`) for completed bookings, tour date ≤ today − 3, no review; each in its own small transaction batch.

- [ ] **Step 1: Failing tests:** tomorrow's accepted booking → one reminder after two ticks; pending/cancelled or day-after-tomorrow → none; completed 3 days ago without review → one review reminder, with review → none; completing a booking → "leave a review" email + in-app; submitting a review → provider notified; provider gets the date reminder in-app only.
- [ ] **Steps 2–4**, **Step 5: Commit:** `feat: reminders and review notifications`

### Task N3.3: Announcements

**Files:** create `app/modules/announcements/{models,schemas,service,router}.py`, `migrations/versions/0010_announcements.py`, template `announcement`, rule handled by `AnnouncementFanout` in `app/integrations/notifications.py` (subscribed to `AnnouncementPublished` instead of a TOML rule); rate limit `ANNOUNCEMENT = parse("10/hour")`; access matrix; docs. Tests: `tests/integration/test_announcements.py`.

**Interfaces (produces):** `POST /admin/announcements` body `AnnouncementCreate(title: 1–120, body: 1–2000, audience: Literal["all","travelers","providers"])` → `202 AnnouncementOut(id)`; audited `announcement.published` (metadata: audience only). Fan-out: active users of the audience, pages of 500 by id, `ingest` with `channel=in_app`, key `evt:<event_id>:announcement:<user_id>`.

- [ ] **Step 1: Failing tests:** audience filtering (suspended users skipped); 1,200 users → 1,200 in-app notifications, no email deliveries; an error injected after the first page, then a second drain → still exactly 1,200; non-admin → per matrix; 11th in an hour → 429.
- [ ] **Steps 2–4**, **Step 5: Commit:** `feat: admin announcements`

### Task N3.4: Admin deliveries, retry and direct send

**Files:** create admin router in `notifications/router.py`; schemas; error catalog (`422 UNKNOWN_TEMPLATE`, `422 TEMPLATE_DATA_INVALID`, `409 NOTHING_TO_RETRY`; reuses `409 IDEMPOTENCY_CONFLICT`); access matrix; docs. Tests: `tests/integration/test_notifications_admin.py`.

**Interfaces (produces):** D§10 admin table. `AdminDeliveryOut(id, notification_id, recipient_id, type, channel, status, skip_reason, attempts, provider, last_error_code, address_masked, next_attempt_at, sent_at, created_at)`; `AdminNotificationOut` with `deliveries` and `attempts`; `POST /admin/notifications` body `DirectNotification(recipient_id: str, type: str, channel: Channel | None, data: dict[str, Any])` + optional `Idempotency-Key` (same validation as bookings) → `202 DirectNotificationOut(id, deliveries)`; `request_hash = sha256(canonical JSON of body)`; key stored as `api:<admin_id>:<key>`.

- [ ] **Step 1: Failing tests:** filters/paging/total; address masked; detail shows attempts; retry dead → `pending`, `attempts=0`, then sent on drain, audit row; retry with nothing failed → 409; direct send happy path; unknown type → 422 `UNKNOWN_TEMPLATE`; missing variable → 422 `TEMPLATE_DATA_INVALID` with `details.missing`; same key + body → same id; same key + other body → 409; unknown recipient → 404.
- [ ] **Steps 2–4**, **Step 5: Commit:** `feat: admin notification tools`

### Task N3.5: Retention, gauges and failure alert

**Files:** create `notifications/retention.py`; add `retention` job to the tick; `core/metrics.py` (`notifications_queue_depth{status}`, `outbox_oldest_pending_seconds`, `outbox_events_total{type,outcome}`); dead-delivery alert through `ErrorAlerts` (new method `deliveries_failing(count)`, same hourly cooldown). Tests: `tests/integration/test_retention.py`, `tests/integration/test_metrics.py` (extend).

**Interfaces (produces):** `async def purge(sessions, now, limit=1000) -> int` per D§11 item 4.

- [ ] **Step 1: Failing tests:** processed events > 30 days deleted, pending/dead kept; addresses nulled on final deliveries > 30 days; notifications > 180 days deleted with children; at most 1000 per table per run; gauges appear on `/metrics` after a drain; a delivery going dead triggers one alert email per hour.
- [ ] **Steps 2–4**, **Step 5: Commit:** `feat: notification retention and metrics`. Open PR "Notifications N3", merge when green, **stop for Ahmed**.

---

# Phase N4 — Website (PR 4)

Follows `docs/frontend/design-system.md` (navy `#003366`, turquoise accent on navy only, Poppins) and the existing patterns: TanStack Query hooks in a feature `api.ts`, openapi-fetch client, MSW handlers in `src/test/`, Radix dropdown.

### Task N4.1: Hooks and the bell

**Files:** create `frontend/src/features/notifications/{api.ts,NotificationBell.tsx,NotificationBell.test.tsx}`; modify `src/components/layout/SiteHeader.tsx`, `src/test/handlers.ts`.

**Interfaces (produces):** `useUnreadCount()` (`refetchInterval: 60_000`, `refetchIntervalInBackground: false`, refetch on focus; disabled when signed out), `useNotifications({ unread })` (infinite query on the cursor), `useMarkRead()`, `useMarkAllRead()` (both invalidate the count and list). `NotificationBell`: bell button with badge (`9+` above 9, hidden at 0, `aria-label="Notifications, 3 unread"`), dropdown of the latest 8 (title, body one line, relative time, unread dot), clicking one marks it read and navigates to `link`, "Mark all as read", "See all" → `/notifications`.

- [ ] **Step 1: Failing tests (Vitest + MSW):** badge counts; hidden when signed out; click marks read and navigates; mark all clears the badge; keyboard opens and moves through the menu.
- [ ] **Steps 2–4:** FAIL → implement → `npm run typecheck && npm run lint && npm test` PASS. **Step 5: Commit:** `feat(web): notification bell`

### Task N4.2: Inbox and preferences pages

**Files:** create `NotificationsPage.tsx`, `PreferencesPage.tsx` (+ tests); modify `src/app/router.tsx` (`/notifications`, `/notifications/settings`, both behind `RequireAuth`, any role), `src/components/layout/UserMenu.tsx` (link "Notifications").

- [ ] **Step 1: Failing tests:** list with All/Unread tabs and "Load more"; empty state; preferences show a switch per category, `account` disabled with "Always on"; saving sends `PUT` and shows a toast; a 422 shows the error.
- [ ] **Steps 2–4**, **Step 5: Commit:** `feat(web): notifications pages`

### Task N4.3: Admin notifications page

**Files:** create `frontend/src/features/admin/notifications/{NotificationsAdminPage.tsx,AnnouncementForm.tsx}` (+ tests); modify admin nav (`src/features/admin/paths.ts`, `AdminLayout.tsx`), router (`/admin/notifications`).

Three tabs: **Deliveries** (filters status/channel/type, table, row → drawer with attempts, "Retry" on failed/dead), **Dead events** (list, "Retry"), **Announcement** (form: title, body, audience; confirm dialog naming the audience).

- [ ] **Step 1: Failing tests:** filters update the query; retry calls the API and refreshes; announcement confirm flow; non-admin never sees the nav item.
- [ ] **Steps 2–4**, **Step 5: Commit:** `feat(web): admin notifications`

### Task N4.4: Journey and release

**Files:** Playwright journey in `frontend/e2e/` (pattern of the existing journeys, `scripts/serve_journeys.py` backend), `README.md`/runbook touch-ups.

- [ ] **Step 1:** Journey: traveler books → provider sees bell count 1 → provider accepts → traveler's bell shows 1, opening it leads to the booking page.
- [ ] **Step 2:** `npm run test:journeys` PASS, full backend suite PASS.
- [ ] **Step 3: Commit:** `test(web): notification journey`. Open PR "Notifications N4: website", merge when green, **stop for Ahmed**.

---

## Execution

Subagent-driven: one fresh implementer and reviewer per task, because N2's tasks hand each other exact interfaces (registry → subscriptions → ingest → delivery) and a shipped mistake here loses or duplicates real emails. The code work runs through Remote Control in `C:\Ahmed\Projects\Tour Packages Marketplace` with Ahmed's GitHub login.
