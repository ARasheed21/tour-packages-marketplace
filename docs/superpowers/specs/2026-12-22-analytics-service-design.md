# Analytics Service — Design

Date: 2026-12-22 · Status: **approved by Ahmed on 2026-12-22 with every default of §15** · Repo: `ARasheed21/tour-packages-marketplace` (main at `2cd1f69`)

A reusable service that counts what visitors and customers do, turns it into daily totals, shows owners and admins useful reports, and collects the history a later pricing engine needs. It knows nothing about tours: the marketplace describes its events, totals and reports in one configuration file. Cited in the plan as N§n.

---

## 1. Intent and why

The marketplace knows who booked. It does not know who looked and left, at which price, or where people stop. Three needs follow:

1. **Providers** want to know whether their tours are seen and whether views become requests.
2. **Admins** want to see where visitors drop out, what people search for and don't find, and which tours carry the site.
3. **The planned pricing engine** needs the price people saw, how far ahead the tour was, how many places were left and whether they asked to book. **This history cannot be recreated later**, so collecting comes before charts.

### What exists today (`main` at `2cd1f69`)

| Part | Where | What it means for this design |
| --- | --- | --- |
| Outbox and relay | `core/outbox.py` | Booking events already exist and are delivered exactly once. **All subscribers of an event share one savepoint**, so an analytics error would also undo and delay the booking emails. §6.3 prevents that. |
| Worker and tick | `core/worker.py`, `modules/jobs/router.py` | The free server sleeps. Scheduled work belongs in the tick, which in practice runs every 4–7 hours. |
| Edge cache | `worker/edge/cache.ts` | The tour list and tour page data are cached for 60 s, so **the API cannot count views itself**. The browser must report them. |
| Tour dates | `GET /tours/{id}/dates` | Not cached: every tour page visit already wakes the API and the database. Reporting a view right after it adds little. |
| Sign-in wall | `RequireAuth` on `/tours/:id/:slug/book` | A visitor must sign in before the booking form. It is a likely drop-out point and needs its own step in the funnel. |
| Price changes | `tours/states.py::EDITABLE` | **A published tour's price cannot be edited.** The provider must unpublish it, edit it, and wait for an admin's approval again. |
| Price model | `Tour.price_per_person` | One price per tour. No price per date or season. |
| Privacy page | `pages/PrivacyPage.tsx` | Promises "No advertising or tracking cookies". This design keeps that true. |
| Module pattern | audit, media, notifications, gateway | A module that imports only `app.core`, `app.contracts` and `app.gateway`, ports in `app/integrations/`, a config file, a boundary test and a reuse kit. Repeated here. |

The last two marketplace facts matter for pricing more than anything in this service: see §12.

## 2. Goals, non-goals, anti-goals

**Goals**

- G1. A module `app/modules/analytics` and a small browser package `frontend/src/analytics/core` that another project can copy. Names such as "tour" appear only in the host's configuration.
- G2. Collect website events and business events, with the price and context seen at that moment.
- G3. Daily totals that stay small and are correct even if they are computed twice.
- G4. Reports for owners (their own data only) and admins.
- G5. An offer history and a pricing data set, readable through one Python function.
- G6. No cookies, no visitor profile, no link between an event and an account.
- G7. A failure in analytics never affects browsing, booking or email.

**Non-goals**: heatmaps, session recordings, advertising attribution, campaign tags, live dashboards, alerts, a query builder, an A/B testing engine, price suggestions. Counting which cards were visible in a list is also left out for now (Q5).

**Anti-goals**: no personal data in any analytics table. No free text in any event (the search words are not stored, only that there were some). No figure used to charge or pay anyone: visitors can block or fake browser events.

## 3. Constraints

- Free hosting without a card. Neon Free: 1 GB per project, 100 compute hours a month, sleep after 5 minutes ([Neon pricing](https://neon.com/pricing)). The whole marketplace shares that 1 GB, so this service gets a budget of about **200 MB**.
- Cloudflare Workers Free: 100,000 requests a day, shared with the API's traffic.
- One Railway instance that sleeps. In-memory state can vanish at any time.
- No new backend or frontend dependency.
- Measured on a local Postgres 16 with made-up rows: about 285 bytes per raw event with its indexes, 338 per daily total, 336 per history row. Totalling a day of 5,000 events took 20 ms. These guide the limits below; real rows will differ somewhat.

## 4. Options compared

| Option | For | Against | Verdict |
| --- | --- | --- | --- |
| Google Analytics or another hosted tool | Ready-made reports | Cookies and a consent banner, data held elsewhere, no provider reports in our site, hard to join with offer history | No |
| Self-hosted Plausible or PostHog | Rich | Need ClickHouse; about [2 GB and 16 GB of memory](https://use-apify.com/docs/self-hosted/analytics). No free host without a card | No |
| Umami | Only Node and Postgres | Still a second server; page-view centred; owner-level access and price context would be added around it | No |
| Cloudflare Analytics Engine | [100,000 points a day free](https://developers.cloudflare.com/analytics/analytics-engine/pricing) | Billing "in the coming months", ties the service to one host | No, but possible later as a store |
| **Own module on Postgres** | Fits the outbox, tick, gateway and roles; portable; exact control of privacy | We build the reports | **Chosen** |

The own module is worth it because the hard parts (events, jobs, access, limits) already exist here. If traffic outgrows Postgres, only the store behind the module changes.

## 5. Architecture

```
Browser                       Cloudflare edge            FastAPI
track("tour_viewed") ─batch─► allow, limit, country ───► POST /api/v1/analytics/events
                                                          1 validate against the event list
                                                          2 resolve subject: owner, price, places
                                                          3 anonymous visit code
                                                          4 insert
BookingCreated… ──────────── outbox relay ─────────────► analytics subscriber (own savepoint)
                                                                    │
                                                         analytics_events (90 days)
Tick ── roll up open days ─────────────────────────────► analytics_rollups (daily totals)
     ── compare offers ────────────────────────────────► analytics_history (changes only)
     ── close days, purge, drop old salts
                                                                    │
Provider and admin pages ◄── reports ───────────────────────────────┤
Pricing engine (later) ◄── read_rollup(), read_history() ───────────┘
```

| Path | Owns |
| --- | --- |
| `app/contracts/analytics.py` | `EventSpec`, `EventProps`, `RollupSpec`, `ReportSpec`, `Subject`, `HistoryItem`. Stdlib and pydantic only |
| `app/modules/analytics/` | `ingest.py`, `visits.py`, `rollup.py`, `history.py`, `reports.py`, `retention.py`, `router.py`, `models.py`, `ports.py`, and `api.py`, the only file other modules may import |
| `app/analytics_config.py` | The marketplace's events, totals, reports and buckets |
| `app/integrations/analytics.py` | The ports, and the mapping from booking events |
| `frontend/src/analytics/core/` | Queue, batching, opt-out. No React, no marketplace names |
| `frontend/src/analytics/events.ts` | The marketplace's typed events and a `useTrack` hook |

Ports the host implements:

```python
class SubjectResolver(Protocol):
    async def resolve(self, session, refs: Sequence[SubjectRef], *, public_only: bool) -> dict[SubjectRef, Subject]
    async def labels(self, session, ids: Collection[UUID]) -> dict[UUID, str]   # names for reports
class HistorySource(Protocol):
    def current(self, session) -> AsyncIterator[HistoryItem]                    # what is on offer now
class RequestContext(Protocol):
    def __call__(self, request) -> VisitContext                                 # address, user agent, country
```

`Subject` is `(id, owner_id, facts)`. Here a subject is a tour, its owner is the provider profile, and the facts are price, currency, days ahead and places left. In a hotel project a subject is a room type; in a shop, a product.

## 6. Collecting

### 6.1 The contract

Each event is declared once:

```python
class QuoteSeen(EventProps):          # extra="forbid"
    item_id: UUID                     # the tour date
    group: Annotated[int, Field(ge=1, le=500)]
    price: Price                      # what the page showed, per person

EventSpec("quote_seen", source="web", props=QuoteSeen, subject=True)
```

Property types may only be numbers, booleans, dates, UUIDs, enums, or text with a strict pattern (such as a slug). A contract test refuses a plain `str`. This makes "no free text" a rule the build checks.

**Website events**

| Event | When | Properties |
| --- | --- | --- |
| `page_opened` | A page is opened | page (a fixed list, not the address) |
| `tours_searched` | Results are shown, once per set of filters | destination, category, sort, has_words, price limits, results: 0 / 1–5 / 6+ |
| `tour_viewed` | Tour page data is on screen | price |
| `sign_in_asked` | The login page opens on the way to the booking form | none |
| `booking_form_opened` | The form is ready | price |
| `quote_seen` | Date and group are chosen and unchanged for 2 s | date, group, price |
| `booking_sent` | The API confirmed the request | date, group, price |
| `booking_refused` | The API refused it | date, group, reason (sold out, group too large, date closed, too many requests, other) |

**Business events**, from the outbox: `booking_requested`, `booking_accepted`, `booking_rejected`, `booking_expired`, `booking_cancelled`, `booking_completed`, `booking_no_show`. They carry the tour, unit price, group, days ahead and total value. The event has no currency or unit price today: the mapping takes the currency from the tour and divides the total by the group.

`BookingCreatedData` gets one optional field, `seats_before`: the places left just before the request. It is additive, so events already queued still parse.

### 6.2 `POST /api/v1/analytics/events`

- Public, no sign-in. At most 20 events and 16 KB per call. Each event has a random id, a name, an optional subject, properties and `age_ms`: how long ago it happened. The call also names the referring site's host once, which is turned into a category and not stored. The server computes the time, so a wrong clock on the device does no harm. Older than 1 h: dropped.
- **Always answers 204** to a well-formed call, also when events are dropped. An old browser tab with a retired event must not see an error. Drops are counted by reason (`unknown`, `invalid`, `subject`, `late`, `bot`, `off`).
- The resolver drops subjects that are not publicly visible. **The server's own values win** for owner, price and places. If the price shown differs from the current one (a cached page), the event keeps the shown price and gets `price_current=false`; the pricing totals leave it out.
- A repeated id is ignored, so the browser may safely retry.
- Limits: 60 calls a minute per address, and 6,000 a day for everyone together. Named policies in the gateway, as elsewhere.
- Obvious bots are dropped by user agent, and visits with over 300 events in a day are left out of the totals.
- `ANALYTICS=off` turns all collecting off without a deploy of code.

### 6.3 Business events must not hurt the booking emails

The subscriber opens its **own nested savepoint, catches every error**, counts it and logs the class name. The event is then still marked as processed and the emails go out. The cost is a possible gap in analytics, which §9's health report shows. The mapping never copies the recipient, the actor, the booking id or a note.

### 6.4 The browser package

`createAnalytics({ endpoint, fetch })` gives `track`, `setAllowed` and `flush`.

- The queue lives in memory only. It is sent 2 s after the last event, at 20 events, and when the page is hidden. Sending soon matters: a report that arrives long after the visit would wake the sleeping server again.
- Sent with `fetch(..., { keepalive: true, credentials: "omit" })` and **without the access token**, not through the shared API client. The server never learns which account it was.
- One retry on 502, 503 or 504 while the page is open. No error is ever shown.
- Until the sign-in state is known, events wait. Providers and admins are then not counted, so owners don't inflate their own figures.
- Off when the browser sends Global Privacy Control, when it is automated, or when the person opted out.

The path says "analytics" openly. Some blockers will stop it, and we don't work around them. Views are therefore undercounted, while bookings from the server are not. **A rate must never divide server bookings by browser views.** Rates use browser events for both sides; the server's count is shown separately (§9).

## 7. Privacy

### 7.1 Counting visits without a visitor

`visit = first 12 bytes of HMAC-SHA256(salt of the day, address + user agent)`; IPv6 uses its /64 network. The salt is random, stored for the day so that a restart doesn't split visits, and **deleted at the first scheduled run after the day has ended and its last events could still arrive (1 h)**, so normally within hours. Neon's 6-hour restore window can hold it a little longer. Until then, someone with full database access could test guesses against the codes; afterwards nobody can. The address and user agent are never stored. This is the approach [Plausible describes](https://plausible.io/data-policy).

A **visit** here means *one browser on one UTC day*. What follows from that:

- Visits can be added up across days without double counting. "Unique visitors this month" cannot be known, and the reports never claim it.
- Someone who looks today and books tomorrow is two visits, so same-day rates understate the true result.
- Phones that share one mobile network address and the same browser version can merge into one visit.

### 7.2 What the law side looks like

This is my reading, not legal advice.

- **EU.** Leaving out cookies does not by itself settle consent. The [EDPB's guidelines](https://edpb.europa.eu:443/system/files/2024-10/edpb_guidelines_202302_technical_scope_art_53_eprivacydirective_v2_en_0.pdf) treat a script that makes the browser send information as covered by the ePrivacy rule. Some countries exempt simple audience measurement. [France's conditions](https://cnil.fr/fr/cookies-solutions-pour-les-outils-de-mesure-daudience) are: only for the site itself, anonymous statistics only, no combining with other data, no tracking across sites. They also recommend informing people and keeping data at most 25 months. The design follows these, but **using the totals for pricing may go beyond "audience measurement"**, and other countries differ. An EU-wide exemption is proposed but was [not law in November 2026](https://clearanalytics.eu/blog/digital-omnibus-cookies).
- **Egypt.** The data protection law's executive regulations took effect in November 2025 with [one year to comply](https://www.shandpartners.com/insights/briefings/telecoms-media-technology/the-issuance-of-the-executive-regulations-of-the-data-protection-law-and-the-establishment-of-the-data-protection-centre/), so that year has passed. This concerns the whole marketplace (accounts, bookings, hosting in Frankfurt), not just analytics.
- **So:** ask a lawyer before real marketing starts, on both points. If consent is needed, `setAllowed` is the one place to connect a banner; nothing else changes.

### 7.3 For the visitor

The privacy page gains a "Counting visits" part: what is counted, for how long, and a switch to turn it off. The switch saves one value in the browser, only when someone uses it. Breakdowns by country and source hide groups under 5 visits.

Since no event can be traced to a person, there is nothing to export or erase per account. For a business owner who leaves, `forget_owner(owner_id)` removes their rows.

## 8. Data model (migration `0020_analytics`)

| Table | Columns | Kept |
| --- | --- | --- |
| `analytics_events` | id, day, name, occurred_at, source, visit, owner_id, subject_id, country, device, channel, props jsonb. Index (day, name) | 90 days, or less if over 600,000 rows |
| `analytics_rollups` | day, rollup, event, key, owner_id, subject_id, dims jsonb, events, visits, value. Primary key (day, rollup, event, key); indexes on (rollup, owner_id, day) and (rollup, subject_id, day) | 25 months for detailed ones, no limit for the plain daily ones |
| `analytics_history` | id, kind, subject_id, item_id, owner_id, values jsonb, valid_from, valid_to. Unique (kind, item_id) where valid_to is null | 25 months after valid_to |
| `analytics_days` | day, rolled_at, closed_at, purged_at, events | no limit |
| `analytics_salts` | day, salt | until the first tick more than 1 h after the day ended |

No foreign keys to host tables, so the module can move. Money is stored with its currency in the properties and never added across currencies.

`channel` is derived from the referring site: direct, search, social, other site. Only the category is stored, never the address. `device` is phone, tablet or computer. `country` comes from Cloudflare: the edge adds `X-Edge-Country`, and the API reads it only on requests with the edge secret.

### Daily totals

A total is configuration, not code:

```python
RollupSpec("offers", events=(...), by=("subject",), dims=("price", "currency", "lead", "seats", "group"),
           where_current_price=True, keep_months=25)
```

| Rollup | Grouped by | Used for |
| --- | --- | --- |
| `site` | nothing | Admin overview |
| `traffic` | channel, country, device (one at a time) | Admin sources |
| `owner` | owner | Provider overview |
| `subject` | owner, tour | Tour tables |
| `demand` | destination, category, results | What people search for and don't find |
| `offers` | tour, price, days ahead, places left, group | Pricing |

Separate totals per level are needed: a visit that saw two tours counts once for the owner and once for each tour, so tour visits can't be added up to owner visits.

Buckets for `offers`: days ahead 0–1, 2–3, 4–7, 8–14, 15–30, 31–60, 61–90, 91+; places left 0, 1–3, 4–9, 10+; group 1, 2, 3–4, 5–8, 9+. Raw events keep exact values for 90 days, so a changed bucket can be recomputed that far back.

**How a day is computed.** In one transaction, under a lock for that day: delete its totals, compute them again from raw events, insert. Running it twice gives the same result. The tick does this for every open day (normally today and yesterday). A day closes 48 h after it ends; later events for it are dropped and counted. Raw events are only deleted for closed days, so a purge can never damage a total. A report that includes today recomputes it if the last run is over 5 minutes old.

### Offer history

At each tick, `HistorySource` lists what is on offer: every future open date of a published tour with price, currency, capacity, places reserved, start and status. The module compares it with the current rows and writes **only changes**. A date that disappears is closed. The result is the booking curve of every date and every price it had. Changes between two ticks are seen only at the next one, so times are accurate to a few hours; events carry exact values.

## 9. Reports

`GET /api/v1/provider/analytics/{report}` and `GET /api/v1/admin/analytics/{report}` with `from`, `to` (at most 366 days), `by=day|week|month`. The module builds both routers; the host supplies who is asking. For providers the owner id **always comes from the session**, never from the request.

| Report | For | Shows |
| --- | --- | --- |
| `overview` | both | Visits, tour views, requests, accepted, value of requests; change from the previous period; daily series |
| `tours` | both | Per tour: visits → form → request, and the rates |
| `funnel` | both | Tour page → asked to sign in → form → date and group chosen → sent, for all or one tour |
| `traffic` | admin | Channel, country, device |
| `demand` | admin | Searches by destination and category, and those with no results; refusals by reason |
| `health` | admin | Browser requests ÷ server requests (how much is blocked), drops by reason, events per day, storage used, last run |

Rules: rates are shown only from 20 visits; below that, "Not enough visits yet". "Value of requests" is never called revenue, because no payment exists. All days are UTC, and the page says so.

**Website.** Provider dashboard → **Insights**: four figures, one daily chart, the funnel, a table of tours, and a period choice (7, 30, 90 days). Admin → **Analytics**: the same plus traffic, demand and health. Charts are small SVG components with a table alternative for screen readers.

## 10. Failure and abuse

| Case | What happens |
| --- | --- |
| Analytics table or code fails | The browser gets an error it ignores; booking events still complete; an error counter rises |
| Tick doesn't run for days | Open days wait and are computed later, at most 7 per tick |
| Someone sends fake views | Address and daily limits, unknown tours dropped, very busy visits excluded. Determined faking remains possible, so these figures never decide money by themselves |
| A flood of events | Over 600,000 raw rows, the oldest closed days are purged early; totals stay |
| A provider asks for another's tour | 404, as elsewhere |
| Clock change or late event | The server's clock counts; late events are dropped and counted |

## 11. Reuse kit

`docs/analytics/README.md`: copy `modules/analytics`, `contracts/analytics.py` and `frontend/src/analytics/core`; create the tables from `schema.sql`; write one config file and three ports; register the routers, the tick job and the subscriber. It includes a worked example for a hotel (room type, night, rate). A boundary test keeps the module free of host imports, and a second test runs the whole module with a **made-up shop configuration**, which is the real proof that it is portable.

If a project isn't FastAPI, the same module can run as its own small service: the collecting endpoint is already plain HTTP, and business events would then arrive through it with an API key. That is not built now.

## 12. What this gives the pricing engine, and what is still missing

**Given:** for each tour, price, days ahead, places left and group size: how many visits saw it and how many asked to book; the booking curve of each date; sold-out and refused demand; searches without results. Read through `read_rollup()` and `read_history()`. Only totals leave the module, never a visitor. The engine can't produce per-person prices from this, by design.

**Missing, and outside this service.** These decide whether a pricing engine can work at all:

1. **Changing a live price.** Today a provider must take the tour offline and wait for approval again. Suggestions would hardly ever be applied, and with prices that never change there is nothing to learn from.
2. **A price per date or season.** With one price per tour, "raise the price for the busy week" can't be expressed.
3. **A record of each suggestion and the provider's answer.** Providers raise prices when demand is high, which makes a simple model believe that higher prices sell more. A [study of hotel managers](https://pubsonline.informs.org/doi/full/10.1287/mnsc.2021.4261) found this effect and used recorded recommendations to correct it.

I suggest designing 1 and 2 together right after this service. The history table records per-date prices without a change to its structure.

## 13. Delivery order (becomes the plan)

| Phase | PR | Content | Visible |
| --- | --- | --- | --- |
| **AN1** | `feat/analytics-1-core` | Module, contract, tables, collecting endpoint, business events, daily totals, offer history, tick, purge | Nothing. Bookings and offer history start being recorded |
| **AN2** | `feat/analytics-2-website` | Browser package, the eight events, edge country, privacy page and switch, admin health report | Privacy page, Admin → Analytics (health) |
| **AN3** | `feat/analytics-3-reports` | All reports, provider Insights, admin Analytics, pricing read functions, reuse kit | Both pages |

One PR and one thread per phase, green CI, merge after Ahmed's go, then a stop for Ahmed to test. The order puts data that can't be recovered first.

## 14. Testing

- **Unit:** property types, buckets, visit codes (same day equal, next day different), channel and device, report arithmetic including zero and under 20 visits.
- **Module with the shop configuration:** collect → total → report, with no marketplace import.
- **Integration:** totals computed twice are equal; two runs at once; late events and closing; purge keeps totals; the history writes only changes; a provider never sees another's data; a repeated id; drops by reason; **a failing analytics subscriber still sends the booking email**.
- **Privacy:** after collecting with a signed-in browser, no table holds the address, user agent, account, email or booking id; old salts are gone; the request carries no token.
- **Browser:** batching, page hidden, waiting for sign-in state, opt-out, Global Privacy Control, one retry, no events for providers. One end-to-end journey from search to request gives the expected funnel.

## 15. Questions for Ahmed (each has a default)

- **Q1. Consent banner.** *Default: no banner; anonymous counting with a switch on the privacy page*, and legal advice before marketing to EU travelers. Alternative: a banner from the start; it is safer, but many people refuse, so there is less data.
- **Q2. How long to keep data.** *Default: raw events 90 days, detailed totals 25 months, plain daily totals without a limit.*
- **Q3. What providers see.** *Default: only their own tours.* Alternative: also an anonymous comparison with similar tours, once there are enough providers.
- **Q4. Country, source and device.** *Default: yes, admin only.* Alternative: leave them out.
- **Q5. Which cards were seen in the tour list.** *Default: not now.* It is the first moment people compare prices, but adds many events. It can be added as one more event.

## 16. Left to the builder

File split inside the module, metric names, the bot pattern list, SVG details, the wording on the pages, and whether totals are built with SQLAlchemy Core or text SQL (dimension names must come from the configuration and match `^[a-z_]{1,40}$`; values are always parameters).
