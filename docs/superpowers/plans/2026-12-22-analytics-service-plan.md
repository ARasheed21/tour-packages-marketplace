# Analytics Service Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status:** approved by Ahmed on 2026-12-22. All three phases are built; where they differ from this plan is in [ADR 11](../../adr/0011-analytics.md).

**Goal:** A reusable analytics module that collects website and booking events without personal data, keeps daily totals and an offer history, and shows reports to providers and admins. It also stores what the later pricing engine needs.

**Architecture:** `app/modules/analytics` imports only `app.core`, `app.contracts`, `app.gateway` and itself. The marketplace describes events, totals and reports in `app/analytics_config.py` and implements three ports in `app/integrations/analytics.py`. The browser sends small batches; booking events come from the outbox; the existing tick does the scheduled work.

**Tech stack:** as before. **No new backend or frontend dependency.**

**Spec:** `docs/superpowers/specs/2026-12-22-analytics-service-design.md` (cited as N§n). Copy both files from `/mnt/project-files/analytics-service/` into `docs/superpowers/{specs,plans}/` in the AN1 PR.

## Global Constraints

- All earlier Global Constraints still apply (layers, error envelope, `RequestModel`, UTC storage, no personal data in logs or metric labels, additive event contract).
- **No analytics table, log line or metric may hold** an address, user agent, account id, email, booking id or typed text.
- **Analytics may fail; nothing else may fail because of it.** The outbox subscriber catches everything inside its own savepoint. The browser package never throws and never shows an error.
- Rates never mix browser and server counts (N§6.4).
- Money keeps its currency and is never added across currencies. Amounts are decimal strings in JSON.
- Scheduled work per tick: at most 7 days totalled, 5,000 rows deleted per table, 5,000 offers compared. The jobs run **after** the existing ones in `tick_jobs`, so they can never use up the time of booking or email jobs.
- Dimension names in SQL come only from the configuration and match `^[a-z_]{1,40}$`. Values are always bound parameters.
- Every route change: `scripts/access_matrix.py`, `docs/openapi.json`, `docs/authorization-matrix.md`, `docs/error-catalog.md` and `frontend/src/api/schema.d.ts` regenerated.
- New settings: `ANALYTICS` = `on`, `ANALYTICS_RAW_DAYS` = 90, `ANALYTICS_DETAIL_MONTHS` = 25, `ANALYTICS_MAX_ROWS` = 600000. The defaults are the production values, so Railway needs no change.
- One PR and one thread per phase, CI green, merge after Ahmed's go, then **stop for Ahmed to test**.

## Review Focus

1. **Booking emails survive a broken analytics subscriber** (AN1.5).
2. **Totals** (AN1.6): computing twice gives equal rows; a purge never touches an open day; closed days are never recomputed.
3. **Privacy** (AN1.4, AN2.2): a search of every analytics table after a signed-in journey finds nothing personal; requests carry no token.
4. **Owner scope** (AN3.1): the owner id comes only from the session.
5. **Database wake-ups** (AN2.2): events are sent within seconds of the page load, not minutes later.

## File Structure

```text
backend/app/contracts/analytics.py             NEW  EventProps, EventSpec, RollupSpec, ReportSpec, Subject, SubjectRef, HistoryItem, VisitContext
backend/app/contracts/events.py                CHANGED  BookingCreatedData.seats_before (optional)
backend/app/analytics_config.py                NEW  events, buckets, rollups, reports
backend/app/integrations/analytics.py          NEW  TourSubjects, OfferSource, visit_context, booking event mapping
backend/app/modules/analytics/
    models.py, ports.py, context.py, visits.py, ingest.py, subscriber.py,
    rollup.py, history.py, retention.py, router.py, reports.py (AN2/AN3), api.py
backend/app/{main,rate_policies,models_registry}.py, core/{config,metrics}.py   CHANGED
backend/app/modules/jobs/router.py             CHANGED  three jobs
backend/app/modules/bookings/{service,events}.py  CHANGED  pass seats_before
backend/migrations/versions/0020_analytics.py  NEW
backend/scripts/export_events.py               CHANGED  also writes docs/analytics/catalog.json
backend/tests/unit/test_analytics_*.py, tests/integration/test_analytics_*.py   NEW
backend/tests/fixtures/shop_analytics.py       NEW  the made-up shop configuration
backend/tests/contract/test_boundaries.py      CHANGED
docs/analytics/{README.md,schema.sql,catalog.json}, docs/adr/0011-analytics.md  NEW
frontend/src/analytics/core/*                  NEW (AN2)
frontend/src/analytics/{events.ts,AnalyticsProvider.tsx}  NEW (AN2)
frontend/worker/edge/headers.ts                CHANGED (AN2)  X-Edge-Country
frontend/src/features/{provider/insights,admin/analytics}/*  NEW
frontend/src/components/charts/*               NEW (AN3)
```

---

## Phase AN1: core and business events (PR `feat/analytics-1-core`)

### Task AN1.1: contract and boundary

- [x] Failing tests first: `EventProps` forbids extra fields; a plain `str` property is refused when the spec is built; names match `^[a-z_]{3,40}$`; dimension names match the pattern; a rollup may only name known events.
- [x] Implement `app/contracts/analytics.py` (N§5, N§6.1, N§8).
- [x] Boundary tests: the module imports only what is allowed; other modules use only `modules/analytics/api.py` (same exceptions for the host files as media).
- [x] `tests/fixtures/shop_analytics.py`: products, two events, two rollups. Used by all module tests below.
- [x] Commit: `feat(analytics): contract and boundary`.

### Task AN1.2: tables

- [x] Models and migration `0020_analytics` with the five tables and indexes in N§8. Downgrade drops them. No foreign keys to host tables.
- [x] Register in `models_registry.py`; the existing migration test passes both ways.
- [x] Commit: `feat(analytics): tables`.

### Task AN1.3: visit codes and context

- [x] `visits.py`: salt per UTC day, created with `INSERT … ON CONFLICT DO NOTHING` and read back, cached in memory; code = first 12 bytes of the HMAC. IPv6 by /64 through `gateway.network_of`.
- [x] Device from the user agent (small pattern list), bot patterns, channel from the referrer's host. Unknown gives `other`, never the raw value.
- [x] Tests: same day and browser equal; next day different; two processes that start at once share one salt; an event from 23:59 received at 00:01 uses yesterday's salt.
- [x] Commit: `feat(analytics): anonymous visits`.

### Task AN1.4: collecting endpoint

- [x] `POST /api/v1/analytics/events` per N§6.2: 204 always for a well-formed call, 422 for a malformed one, 20 events, 16 KB (a new entry in the gateway's body limits), age at most 1 h.
- [x] Policies `ANALYTICS` (`60/minute`, per address) and `ANALYTICS_ALL` (`6000/day`, everyone).
- [x] `TourSubjects.resolve`: one query for tours, one for dates; public tours only; facts are price, currency, days ahead, places left. Sets `price_current`.
- [x] Insert with `ON CONFLICT (id) DO NOTHING`. Counter `analytics_events_total{source,outcome}` with fixed outcomes.
- [x] Tests: every drop reason; repeated id; hidden tour; wrong price; `ANALYTICS=off`; an `Authorization` header changes nothing that is stored; the privacy search (Review Focus 3).
- [x] Commit: `feat(analytics): collect events`.

### Task AN1.5: booking events

- [x] `BookingCreatedData.seats_before: int | None = None`, set in `BookingService.create` before the places are reserved. Regenerate `docs/events/`. A test parses an old payload without it.
- [x] `subscriber.py`: `async with session.begin_nested()` around mapping and insert, `except Exception` → counter and warning with the class name only.
- [x] Mapping for the seven business events. Unit price = total ÷ group; currency from the tour; no recipient, actor, booking id or note.
- [x] Tests: each event gives one row; **with the insert forced to fail, the event is `processed`, there is no analytics row, and the email delivery exists**.
- [x] Commit: `feat(analytics): booking events`.

### Task AN1.6: daily totals

- [x] `rollup.py`: build the SQL from `RollupSpec`; lock per day with `pg_advisory_xact_lock`; delete, compute, insert in one transaction. The key is the first 16 bytes of a SHA-256 over owner, subject and dimensions as a JSON array. Leave out visits with over 300 events.
- [x] `traffic` writes one row set per dimension, not combinations.
- [x] Close a day 48 h after its end. Oldest open day first, at most 7 per run.
- [x] Tests with the shop configuration: totals against a hand-computed table; twice gives equal rows; two at once; a visit that saw two tours counts once for the owner; `price_current=false` left out of `offers`.
- [x] Commit: `feat(analytics): daily totals`.

### Task AN1.7: offer history

- [x] `history.py`: compare `HistorySource.current()` with the open rows, close changed or missing ones, insert new ones. If the 5,000 limit cuts the list short, missing items are **not** closed in that run, and the next run continues after the last item.
- [x] `OfferSource`: future open dates of published tours of approved providers.
- [x] Tests: no change writes nothing; price, capacity, places and status changes; a disappeared date; a returned date; the cut-short case.
- [x] Commit: `feat(analytics): offer history`.

### Task AN1.8: tick, purge, docs, deploy

- [x] Jobs `analytics_rollup`, `analytics_history`, `analytics_cleanup` at the end of `tick_jobs`. Cleanup: raw rows of closed days over 90 days old or over the row limit, expired details and history, old salts.
- [x] Tests: a purge keeps totals; open days are never purged; salts are gone after the first run past the limit; a failing job doesn't stop the others.
- [x] ADR 0011, `docs/analytics/README.md` (first version) and `schema.sql`, threat model section (fake events, salts, owner scope), deploy runbook (settings, off switch).
- [ ] Full suite, PR, merge after go. **Stop for Ahmed to test:** make a booking on the live site, run the Jobs workflow, and see `analytics_rollup` and `analytics_history` above 0 in its log.

**AN1 definition of done:** a live booking creates its analytics row and still sends its emails; history rows exist for every open date; the website is unchanged.

---

## Phase AN2: website (PR `feat/analytics-2-website`)

### Task AN2.1: browser package

- [ ] `core/`: `createAnalytics({ endpoint, fetch, now, storage })` → `track`, `setAllowed`, `flush`, `optOut`, `optedOut`. Memory queue of at most 100, sent after 2 s, at 20 events, and when the page is hidden; body under 16 KB; one retry on 502, 503, 504.
- [ ] No imports outside its folder (an ESLint rule). Off for Global Privacy Control, `navigator.webdriver` and opt-out.
- [ ] Tests with fake timers: batching, hidden page, waiting for permission, a dropped queue on `setAllowed(false)`, retry once, never throws.
- [ ] Commit: `feat(analytics): browser package`.

### Task AN2.2: the eight events

- [ ] `events.ts`: a typed map; a test compares names and properties with `docs/analytics/catalog.json`.
- [ ] `AnalyticsProvider`: waits while the sign-in state loads; allowed for visitors and travelers, not for providers and admins. Uses plain `fetch` with `credentials: "omit"`, **not** `@/api/client`.
- [ ] Place the calls: router (`page_opened`), `ToursPage`, `TourPage` once data is shown, `LoginPage` when `next` is a booking form, `BookPage` (form, quote after 2 s unchanged, sent, refused).
- [ ] React's double effects in development and a refetch must not count twice. Correcting the address (`SAME_PAGE`) is not a new page.
- [ ] Tests per page; no event for a provider; no `Authorization` header.
- [ ] Commit: `feat(analytics): website events`.

### Task AN2.3: edge country

- [ ] `headersForApi` sets `X-Edge-Country` from `request.cf.country` (two letters, else nothing). Visitors' own `X-Edge-*` headers are already removed; extend that test. The API reads it only when the request came through the edge.
- [ ] Commit: `feat(edge): visitor country`.

### Task AN2.4: privacy page and health report

- [ ] "Counting visits" part with the switch (N§7.3). Text in plain words, including how long data is kept.
- [ ] `reports.py` with `health` only, `GET /admin/analytics/health`, and the page Admin → Analytics showing it.
- [ ] Journey test: search → tour → sign in → form → request gives exactly the expected events and one request on the server.
- [ ] Full suite, PR, merge after go. **Stop for Ahmed to test:** visit some tours signed out, see the counts in Admin → Analytics; turn the switch off and see that nothing more is counted.

**AN2 definition of done:** live events arrive with country and channel; browser and server request counts are both visible; the opt-out works; pages are not measurably slower.

---

## Phase AN3: reports and pricing data (PR `feat/analytics-3-reports`)

### Task AN3.1: report API

- [ ] `overview`, `tours`, `funnel`, `traffic`, `demand` per N§9. Two routers from one factory; the host passes a dependency that gives the scope: one owner or everything.
- [ ] Today is recomputed when over 5 minutes old, with a **try**-lock, so two readers never wait for each other. Report routes get a policy of `30/minute` per person.
- [ ] Rates only from 20 visits; country and channel groups under 5 become "Other".
- [ ] Tests: scope (another provider's tour gives 404), empty periods, previous period, week and month grouping, time ranges, a deleted tour shown as "Removed tour".
- [ ] Commit: `feat(analytics): reports`.

### Task AN3.2: provider Insights

- [ ] Read the dataviz skill first. `components/charts`: a daily bar or line chart and a funnel in SVG with the site's colour tokens, keyboard and screen-reader table.
- [ ] Provider → Insights (N§9) with period choice and an empty state for a new provider. A note: days are UTC, and some visitors block counting.
- [ ] Commit: `feat(analytics): provider insights`.

### Task AN3.3: admin Analytics

- [ ] The same with all tours, traffic, demand and health as tabs.
- [ ] Commit: `feat(analytics): admin analytics`.

### Task AN3.4: pricing data and reuse kit

- [ ] `api.py`: `read_rollup(session, name, subject_ids, start, end)`, `read_history(session, kind, subject_ids, start)`, `forget_owner(session, owner_id)`. Typed results, documented meaning of each bucket.
- [ ] `docs/analytics/README.md`: copy steps, the ports, the hotel example, and "What these numbers can't tell you" (N§6.4, N§7.1).
- [ ] Full suite, status and roadmap documents updated in place, PR, merge after go. **Stop for Ahmed to test:** Insights as a provider and Analytics as an admin.

**AN3 definition of done:** each provider sees only their own figures; the shop configuration passes the whole module test without a marketplace import; the pricing functions return the documented data.

---

## After AN3

Suggested next, each with its own design: changing a live price together with prices per date (N§12, needed before any pricing engine), then rule-based price suggestions with a record of each answer.
