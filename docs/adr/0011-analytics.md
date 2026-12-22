# 11. Our own analytics: anonymous events and daily totals in Postgres

**Decision.** Visits and bookings are counted by a module of our own, `backend/app/modules/analytics/`,
in the same database. It imports nothing from the marketplace: events, totals and buckets are declared
in `app/analytics_config.py`, and `app/integrations/analytics.py` says what a subject (a tour) is, what
is on offer, and what a booking event means. Raw events are kept for 90 days. The tick turns them into
daily totals, and writes each change of an offer (price, capacity, places) into a history.

**Why.** Providers must see only their own numbers, and the planned pricing engine needs the price,
the days ahead and the places left at the moment someone looked. A hosted tool holds the data elsewhere
and needs a consent banner; the self-hosted ones need a second server, and there is no free host for
it. The outbox, the tick, the rate limits and the roles were already here.

**Consequences.**

- Nobody can be recognised, so there are no "unique visitors this month": a visit is one browser on
  one UTC day.
- Website events can be faked or blocked, and server events can't. A rate never divides one by the other.
- Totals are always computed from the start of the day under a lock, so running twice is harmless. A day
  is final 48 hours after it ended, and only then may its raw events go.
- An analytics error never fails an event of the outbox. The cost is a possible gap in the numbers.
- History is as exact as the tick, half an hour.

**Where AN1 differs from [the plan](../superpowers/plans/2026-12-22-analytics-service-plan.md):**

- The history closes a missing offer also in a run that hit its limit, but only inside the part of
  the list it read. With the plan's rule, a list that is always longer than the limit would never
  have closed the offers in its first part. Where to go on is kept in a sixth, normally empty table,
  `analytics_cursors`, because the server restarts between ticks.
- Cleaning up deletes 5,000 rows per statement, and repeats that for up to 5 seconds. With 5,000 a run,
  a flood of events would come in faster than it goes.
- The rate policies are in the module's router, as in media and audit, so they move with it.
- Money has a total of its own (`bookings`), always split by currency. In the other totals a visit
  with two currencies would have counted twice.
- A total can also leave out events by any shown value (`current=("price",)`), not only the price.

**Where AN2 differs:**

- The number of dropped events is kept in a small table, `analytics_drops` (migration 0021). The health
  report was to show drops by reason, but the metrics start at 0 whenever the server wakes up.
- The health report takes `days` (up to 90) instead of `from` and `to`: it counts raw events, and those
  are gone after 90 days.
- A date and group also count as chosen when the request is sent within the 2 seconds. Otherwise the
  funnel would show more requests than choices.
- The browser package has `setOptedOut(true or false)` instead of `optOut()`, because the switch goes both
  ways, and `refusedByBrowser()`, so that the privacy page can say why the switch is off.
- Coming from a mail or sign-in page of Google or Yahoo is no longer a visit from a search.

**Where AN3 differs:**

- 60 calls a minute per person instead of 30: a page asks for three reports at once.
- A finished day is also computed again if its last total is from before its last events could
  arrive. Otherwise a report just after midnight would show yesterday as it was at the last tick.
- A report never closes a day. Days close in order, so one that closed the newest first would make the
  scheduled job skip the others.
- The two routers come from one factory. The reports are declared in the configuration (`ReportSpec`),
  so the module has no word for a tour, a request or an acceptance.
- The figures show the number of the days before, not a change in percent, which says little about
  small numbers. It is left out when counting began later.
- Two small charts, visits and requests, instead of one: they have different scales. 90 days are shown
  by week.
- Small groups are also left unnamed for devices, not only for countries and sources.

([spec](../superpowers/specs/2026-12-22-analytics-service-design.md))
