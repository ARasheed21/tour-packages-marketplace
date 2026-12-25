# 15. Price suggestions: written rules in a package of our own, and the provider decides

**Decision.** The dates page suggests a price for each coming date of a live tour. The arithmetic is in
`pricing-engine`, a small package in its own public repository, installed from a release at a fixed address with its
checksum. The rules for tours, the facts and the saved suggestions are here
([how it works](../pricing/README.md)). A provider uses or dismisses a suggestion; the system never changes a price.

**Why.** There are too few bookings to learn from, so a model would guess. Written rules can be
explained in one sentence each, and saving every suggestion with its facts and its answer collects what a
model would need later. A package without a database can be used by another project and tested alone.
One that only suggests can't do harm that nobody notices.

**Consequences.**

- Whoever reads or writes suggestions takes the tour's full lock, then the date's, then the
  suggestion's. Asking for them holds the provider's row before the tour's, because saving one refers to
  it: a suspension takes the two in that order. The scheduled run skips rows that somebody holds.
- "Use" collects the facts again and goes through only if the engine still gives that price, from the same
  current price. The reasons may have other numbers by then, and are saved as they are at that moment.
- Requests that wait for an answer never raise a price: anybody can send them.
- Other providers appear only as the middle of their public prices, from five of them or more.
- Views of a tour aren't used: they can be faked.
- The lowest price is the provider's secret. It isn't in the audit log, which admins read.
- The build downloads the package from GitHub. If GitHub is down, no new version can be deployed.

**Where this differs from [the plan](../superpowers/plans/2026-12-25-pricing-plan.md), or says more:**

- `many_left` also looks at places that waiting requests hold. A price isn't lowered while people are asking.
- An open suggestion that still holds keeps its id, but its sentences and facts are brought up to date.
- "About $150" is in whole dollars from $10, and exact below.
- The highest suggestion is what the price column has room for.
- With the switch off, "use" is refused, and dismissing still works.
- Dismissing twice keeps the first reason.
- `price_at` and `last_change` work on a log that was read once, so a hundred dates cost one query.
- The results count before and after for the same suggestions. The plan left one whose time after the answer
  isn't over out of "after" only, which would compare two different groups.
- Averages are all bookings divided by all days, not the mean of one average per date. A date that was made
  an hour before its answer would otherwise count as many bookings a day.
