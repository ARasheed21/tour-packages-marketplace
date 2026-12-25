# 14. Prices: a live edit, an own price per date, and a saved "from" price

**Decision.** A provider can change a live tour's price at once, without a new approval
(`PUT /provider/tours/{tour_id}/price`), and give a date a price of its own
(`tour_dates.price_per_person`, empty: the tour's price). One module, `tours/pricing.py`, decides
what a date costs, for search, booking and analytics. The lowest price that can be booked is saved on
the tour (`tours.from_price`), and lists show, sort and filter by it. Every change is a row in
`price_changes`, and an entry in the audit log.

**Why.** Taking a tour offline and waiting for an admin to change a number kept providers from ever
changing it, and one price for all dates can't follow a busy Friday. What an admin approves is the text
and the photos. The price was already safe to change: a booking copies it, and one that was sent with
another price is refused with `409 PRICE_CHANGED`.

**Consequences.**

- Whoever changes a price, a date, its places or its status takes the tour's full lock from the start
  and brings `from_price` up to date. A booking holds the tour with a shared lock, so it gets the old
  or the new price, never a mix.
- A booking never writes `from_price`. Travelers of one tour would wait for each other. So when the
  cheapest date sells out or starts, the scheduled tick corrects the lists (`from_prices`), usually
  within half an hour. The tour's own page works it out from its dates and is right at once.
- "From" appears only when the dates that can be booked have different prices (`prices_differ`).
- Existing bookings keep their price. After a cut, a traveler who can still cancel for free may do so
  and book again for less. The provider reads that before confirming.
- `PRICE_CHANGED` names the price of the date, and the booking form keeps it for that date only.
- The time of a change is the clock's, read while the tour's lock is held. `now()` is the start of the
  transaction: of two changes that wait for each other, the later one could get the earlier time, and
  `price_at` would work back to a wrong price.
- A date's price can change until it starts, also while the date is closed or has bookings.
- The version before this one ignores prices of dates: see [rolling back](../runbooks/rollback.md).

**Where this differs from [the plan](../superpowers/plans/2026-12-25-pricing-plan.md), or says more:**

- `price_changes` points to the date and its tour together, so a row can't name another tour's date.
- `TourCardOut.prices_differ` is new: a tour at 50 with dates at 50 and 80 has to say "From", and the
  two saved prices alone can't tell. It costs one query per page of the list.
- `TourOut` has `from_price` too, for the provider's and the admin's lists.
- `lock_own_date` always takes the tour's full lock. Each of its callers needs it.
- A new date's `created_at` is the clock's time after the lock, for the same reason as above.
- `price_at` skips the time when an offline tour had no price, and uses the next one.
- The log and the audit entry are also written for a tour that is offline.
- The search on `from_price` has no index: with 5,000 tours the list takes 6 ms, as before.
