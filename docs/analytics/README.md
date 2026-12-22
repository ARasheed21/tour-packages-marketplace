# The analytics service

Counts what visitors and customers do, without knowing who they are, and keeps the history of what
was on offer at which price. The module is built to be copied into another project. The design and
its reasons are in the [spec](../superpowers/specs/2026-12-22-analytics-service-design.md), the
decision in [ADR 11](../adr/0011-analytics.md).

Phases: **AN1** (this one: collecting, booking events, daily totals, offer history), AN2 (the website
sends its events, the privacy page, a health report) and AN3 (reports for providers and admins, and
reading functions for the pricing engine). Until AN2 the website sends nothing, so only bookings and
offers are recorded.

## What is recorded

| What | From | Where |
| --- | --- | --- |
| Website events, such as `tour_viewed` and `quote_seen` | `POST /api/v1/analytics/events` | `analytics_events` |
| Booking events, such as `booking_requested` | the outbox | `analytics_events` |
| Every open future date with its price, capacity and places | compared at each tick | `analytics_history` |

[`catalog.json`](catalog.json) lists every event with its properties. It is written from
`backend/app/analytics_config.py` by `scripts/export_events.py`; do not edit it by hand.

An event has the time, the tour and its provider, and its properties. Website events also have a
visit code, the kind of device (phone, tablet, computer), the kind of source (direct, search, social,
other) and the country. **Never** an address, a browser's name, an account, an email, a booking id, or
words someone typed.

## Sending events

```text
POST /api/v1/analytics/events
{
  "events": [
    {"id": "<random uuid>", "name": "tour_viewed", "subject_id": "<tour id>",
     "props": {"price": "50.00"}, "age_ms": 1200}
  ],
  "referrer": "www.google.com"
}
-> 204
```

- At most 20 events and 16 KB a call, 60 calls a minute per address, 6,000 a day for everyone.
- `204` for every well-formed call, also when events are dropped. Why is in the metric
  `analytics_events_total{source,outcome}`: `unknown` name, `invalid` properties, `subject` not
  public, `late` (over an hour old), `bot`, `off`; else `stored`, or `duplicate` for a repeated id.
- The server fills in or replaces the currency, days ahead, places left and owner. The price the page
  showed stays, with `price_current: false` if it was no longer right.

## The visit code

`HMAC-SHA256(secret of the day, address + browser)`, 12 bytes, IPv6 by its /64 network. So a visit is
**one browser on one UTC day**. The secret is random and deleted by the first tick more than an hour
after the day ends. From then on nobody can check a guess. Visits can be added up over days;
"unique visitors this month" can't be known.

## Daily totals

`analytics_rollups` has one row per day, total, event and group:

| Total | Grouped by | Kept |
| --- | --- | --- |
| `site` | nothing | for good |
| `owner` | provider | for good |
| `subject` | provider and tour | 25 months |
| `traffic` | source, country, device, one at a time | 25 months |
| `bookings` | tour and currency, with the value of the bookings | 25 months |
| `demand` | place, category and number of results of a search | 25 months |
| `refusals` | tour and reason | 25 months |
| `offers` | tour, price, currency, days ahead, places left, group size | 25 months |

- Use `visits` of the level you ask about. A visit that saw two tours counts once for the provider and
  once for each tour, so tour visits don't add up to the provider's.
- `visits` is 0 for booking events: they come from the server.
- `offers` leaves out events that showed an old price.
- Buckets: days ahead 0–1, 2–3, 4–7, 8–14, 15–30, 31–60, 61–90, 91+; places left 0, 1–3, 4–9, 10+; group
  1, 2, 3–4, 5–8, 9+. Days ahead are whole days, rounded down.

## The scheduled jobs

At the end of `POST /internal/tick`:

- `analytics_rollup`: computes every open day again, oldest first, at most 7. The answer is how many
  days, so it is at least 1. A day closes 48 hours after it ended.
- `analytics_history`: compares up to 5,000 offers with the history and writes what changed. The
  answer is how many offers appeared, changed or went, so 0 is normal on a quiet day.
- `analytics_cleanup`: deletes old secrets, raw events of closed days after 90 days (or earlier over
  600,000 rows), and detailed totals and ended history after 25 months. Runs for about 5 seconds at most.

## Settings

`ANALYTICS` (`on`), `ANALYTICS_RAW_DAYS` (90), `ANALYTICS_DETAIL_MONTHS` (25), `ANALYTICS_MAX_ROWS`
(600,000). `ANALYTICS=off` stops collecting; what is stored is still totalled and cleaned up.

## Looking at the data

Until the reports exist, in Neon's SQL editor:

```sql
-- Bookings of the last days
SELECT day, event, sum(events), sum(value) FROM analytics_rollups
WHERE rollup = 'bookings' GROUP BY day, event ORDER BY day DESC, event;

-- How one tour's offers changed
SELECT values->>'starts_at' AS starts, values->>'price' AS price, values->>'reserved' AS taken,
       valid_from, valid_to
FROM analytics_history WHERE subject_id = '<tour id>' ORDER BY starts, valid_from;
```

## Adopting it in another project

Copy `app/contracts/analytics.py` and `app/modules/analytics/`. It uses `app.core` (database base,
clock, error catalog, request model), `app.gateway` (rate limits, `network_of`) and the `Envelope` of
`app/contracts/events.py`. Create the tables from [`schema.sql`](schema.sql) or the migration
`0020_analytics.py`. Then:

1. Declare the events, facts, buckets and totals, like `app/analytics_config.py`. A property that
   could hold typed text, or a total that doesn't fit its events, stops the start.
2. Write the ports (`app/modules/analytics/ports.py`): a `SubjectResolver`, a `HistorySource` for each
   kind of thing on offer (or none), and a function that gives a request's address and browser.
3. In the app: an `AnalyticsContext` on `app.state.analytics`, the router, a body limit of 16 KB for
   it, and an `AnalyticsSubscriber` with a function from your events to `ServerEvent`.
4. In the scheduler, in this order: `roll_up_days`, `compare_offers`, `clean_up_analytics`.

`backend/tests/fixtures/shop_analytics.py` is a complete small example, a shop with products, and
`tests/integration/test_analytics_module.py` runs the module with it.
