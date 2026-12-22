# 9. Tour times: a local start and a zone as the truth, UTC instants derived

**Decision.** A tour has one IANA time zone (`tours.time_zone`, such as `Africa/Cairo`) and a usual
start time (`tours.default_start_time`). Each date keeps its local calendar day (`date`) and its local
start (`start_time`). From those, one function (`app/modules/tours/times.py: tour_times`) derives two
stored instants: `starts_at`, and `ends_at`, the local midnight after the tour's last day. Every rule
that asks "has the tour started?" uses `starts_at`: booking, accepting, the penalty for cancelling,
expiry, completion, reminders. A local time that doesn't exist that day (clocks jump forward) is
refused with `TIME_NOT_IN_ZONE`; one that exists twice (clocks go back) takes the first. Python reads
zones only from the pinned `tzdata` package, never from the system.

**Why.** "Today" in UTC is the wrong day for half the world, and a calendar day alone can't say
whether a 09:00 tour in Cairo has started. A zone on every date asks the provider the same thing again
and again, and a zone on the destination doesn't work for countries with several zones (it is only the
backfill hint). Storing only UTC instants would let a government's change of daylight saving rules
move a 09:00 tour to 08:00 without anyone noticing; computing in SQL with `AT TIME ZONE` would mix
Postgres's zone data with Python's and leave nothing to index.

**Consequences.** Two representations must stay in step, so only `place()` writes the instants:
when a date is added or moved, and when a tour's zone or length changes (refused with
`DATE_HAS_BOOKINGS` while a date that hasn't started has open bookings; our team can move one date,
and the traveler is told with `TourTimeChanged`). When a `tzdata` update arrives, the
`tour_times_refresh` job recomputes the instants of dates that haven't started, in batches, so the local
time stays what the provider set. Dates that have started keep their instants: they are history.
Migration 0016 gave existing tours the zone of their destination's country when it has only one,
else UTC (the provider sees a notice to check it), and every date 09:00.
