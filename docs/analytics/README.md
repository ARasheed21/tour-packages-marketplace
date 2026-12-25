# The analytics service

Counts what visitors and customers do, without knowing who they are, and keeps the history of what
was on offer at which price. The module is built to be copied into another project. The design and
its reasons are in the [spec](../superpowers/specs/2026-12-22-analytics-service-design.md), the
decision in [ADR 11](../adr/0011-analytics.md).

Built in three phases: AN1 (collecting, booking events, daily totals, offer history), AN2 (the website
sends its events, the privacy page, a health report) and AN3 (reports for providers and admins, and
reading functions for the pricing engine).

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
- `tour_viewed` and `booking_form_opened` are about the whole tour, so they carry its listed "from"
  price. The events about a date (`quote_seen`, `booking_sent`) carry what that date costs.

## The website's part

`frontend/src/analytics/core` collects events in memory and sends them 2 seconds after the last one,
at 20 events, or when the page is hidden. It sends them once more after a 502, 503 or 504, which a server that is
waking up answers. It never throws, never shows an error and imports nothing (a lint rule), so it can be
copied. `events.ts` next to it has this website's events; a test compares them with `catalog.json`.

- Requests carry no access token and no cookie, so the API can't know whose they are.
- Providers and admins are not counted. Until it is known who is signed in, events wait.
- Nothing is sent when the browser asks for it (Global Privacy Control), when it is automated, or
  after someone switched it off on the privacy page. That choice is the only thing ever kept in the browser
  (`localStorage`, `analytics-opt-out`), and only once it is made.
- `setAllowed` is the place to connect a consent banner, should one be needed.
- A page counts when it names itself (`useDocumentTitle`), so an address that only leads to the login
  doesn't. A tour, a list or the booking form counts once while it is on screen.
- A date and group count as chosen after 2 seconds, or at once when the request is sent.
- The country comes from Cloudflare: the edge adds `X-Edge-Country`, and the API believes it only from the
  edge.

## The reports

| Report | Providers | Admins | Shows |
| --- | --- | --- | --- |
| `overview` | yes | yes | Visits, tour views, requests, accepted, value of requests; the days before; a series by `day`, `week` or `month` |
| `tours` | yes | yes | Per tour: visits at each step, shares, requests and their value. The 100 most visited |
| `funnel` | yes | yes | Visits that reached each step, for all tours or one (`subject_id`) |
| `traffic` | | yes | Source, country and device |
| `demand` | | yes | Searches by place and category, those that found nothing, and refused requests by reason |

`GET /api/v1/provider/analytics/{report}` and `/api/v1/admin/analytics/{report}`, with `from` and `to` (UTC
days, both included, at most 366; default the last 30 days) and 60 calls a minute per person. On the
website: Provider → Insights and Admin → Analytics.

- A provider's own id comes from the sign-in. Nothing in a request can change it, and another
  provider's tour answers `404`.
- Reports read the daily totals. Today, and yesterday until an hour after midnight UTC, are computed
  again when they are over 5 minutes old. Whoever finds that being done takes what is there.
- Shares appear from 20 visits. Sources, countries and devices with fewer than 5 visits go together
  without a name.
- `previous` is null when counting began later than the days before: unknown is not 0.

### What these numbers can't tell you

- **How many people.** A visit is one browser on one UTC day. Someone who looks today and books
  tomorrow is two visits, so the share that books is really higher.
- **All visits.** Some browsers block counting. Requests, acceptances and values come from the
  server and are complete, so never divide them by visits: the shares compare browser with browser.
- **An exact path.** Each step counts the visits that reached it, not whether they passed the ones
  before. The login step is only for those who weren't logged in.
- **Income.** The value is what the requests add up to, also declined and cancelled ones.
- **Proof.** Visits can be faked. Don't charge or pay anyone by them.

## Reading the data from other code

`app/modules/analytics/api.py` is the only file other modules may import. It never gives out a single
event or a visit.

```python
rows = await read_rollup(session, "offers", [tour_id], date(2026, 12, 1), date(2026, 12, 31))
# RollupRow(day, event="quote_seen", owner_id, subject_id, events=9, visits=7, value=None,
#           dims={"price": "50.00", "currency": "USD", "lead": "4-7", "seats": "10+", "group": "3-4"})
rows = await read_history(session, "tour_date", [tour_id], since)
# HistoryRow(item_id, subject_id, owner_id, valid_from, valid_to,
#            values={"price": "50.00", "currency": "USD", "capacity": 10, "reserved": 3, ...})
await forget_owner(session, owner_id)  # a provider who left; the caller commits
```

In `offers`, `lead` is whole days until the start, `seats` the places left and `group` the travelers (the
buckets are [below](#daily-totals)). They are None where the event doesn't say: `tour_viewed` has no
date yet. `visits` is 0 for booking events. `read_history` gives the price and the places taken of every
date over time, as exact as the scheduled job, a few hours. Since phase CP2 of the
[cancellation policies](../adr/0012-cancellation-policies.md) it also has `policy_id` and `free_hours`,
until when cancelling is free: `None` means never, and a missing field means not known.

## The health report

`GET /api/v1/admin/analytics/health?days=7`, shown in Admin → Analytics → Is counting working?: the events of the last days,
what was dropped and why, how many of the booking requests the browsers reported too (`cross_checks` in
the configuration), and the storage used. It counts the raw events when it is asked, so a visit of a
minute ago is in it.

Drops are also kept in `analytics_drops`, one row per day, source and reason, because the metric starts
at 0 each time the server does. Repeated events and those that came while `ANALYTICS=off` are not in it,
nor are calls that a rate limit refused.

To try it yourself, use a normal window and stay signed out or sign in as a traveler. Your own visits as
an admin don't count.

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
  600,000 rows), and detailed totals, drops and ended history after 25 months. Runs for about 5 seconds at most.

## Settings

`ANALYTICS` (`on`), `ANALYTICS_RAW_DAYS` (90), `ANALYTICS_DETAIL_MONTHS` (25), `ANALYTICS_MAX_ROWS`
(600,000). `ANALYTICS=off` stops collecting; what is stored is still totalled and cleaned up.

## Looking at the data

Beyond the reports, in Neon's SQL editor:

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
`app/contracts/events.py`. Create the tables from [`schema.sql`](schema.sql) or the migrations
`0020_analytics.py` and `0021_analytics_drops.py`. Then:

1. Declare the events, facts, buckets, totals and reports, like `app/analytics_config.py`. A property that
   could hold typed text, or a total that doesn't fit its events, stops the start.
2. Write the ports (`app/modules/analytics/ports.py`): a `SubjectResolver` (with the names for reports), a `HistorySource` for each
   kind of thing on offer (or none), and a function that gives a request's address and browser.
3. In the app: an `AnalyticsContext` on `app.state.analytics`, the two routers, a body limit of 16 KB for
   it, and an `AnalyticsSubscriber` with a function from your events to `ServerEvent`. For the reports,
   `report_router(prefix, tag, scope, everything=…)` once for owners and once for staff. `scope` is your
   dependency that checks who is asking and returns their owner id, or None for everything.
4. In the scheduler, in this order: `roll_up_days`, `compare_offers`, `clean_up_analytics`.
5. In the website: copy `frontend/src/analytics/core`, call `createAnalytics({ endpoint })` once, then
   `setAllowed(true)` for those who may be counted, and `track({ name, subjectId, props })`.

`backend/tests/fixtures/shop_analytics.py` is a complete small example, a shop with products, and
`tests/integration/test_analytics_module.py` and `test_analytics_reports.py` run the module with it.

### Example: a hotel

A subject is a room type, its owner the hotel, an item one night.

```python
class RoomFacts(EventProps):
    price: Price | None = None      # a night
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    days_ahead: int | None = None   # until the night
    rooms_left: int | None = None

class NightChosen(EventProps):
    item_id: UUID                   # the night
    price: Price                    # what the page showed

EventSpec("room_viewed", "web", subject=True)
EventSpec("rate_seen", "web", NightChosen, subject=True, item="item_id", shown=("price",))
EventSpec("stay_booked", "server", Stay, subject=True)

RollupSpec("rates", events=("rate_seen", "stay_booked"), by="subject",
           dims=("price", "currency", "lead", "left"), current=("price",))
```

`SubjectResolver.resolve` looks up the room type and the night, `HistorySource.current` lists every night
still for sale with its rate and rooms left, and `funnel` is `room_viewed`, `rate_seen` and the browser's own
event for a sent booking.
