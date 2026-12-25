# Price suggestions

Providers of live tours see a suggested price next to each coming date, with the reasons. They use it or
dismiss it. Nothing changes a price by itself, and no AI is involved: the prices come from written rules.
Why it is built this way: [ADR 15](../adr/0015-price-suggestions.md). The full design is in the
[spec](../superpowers/specs/2026-12-24-pricing-design.md).

## Where things are

| Place | What it does |
|---|---|
| [`pricing-engine`](https://github.com/ARasheed21/pricing-engine) | A small Python package of our own. Adds up rules, keeps to limits, rounds, writes the reasons. Knows nothing about tours or databases |
| `app/pricing_config.py` | The rules, limits, steps and sentences for tours |
| `app/integrations/pricing.py` | Collects the facts for the rules, in at most four queries for a whole tour |
| `app/modules/pricing/` | Saves, uses and dismisses suggestions, and the lowest price |
| `app/modules/pricing/report.py` | The results for admins |
| `app/modules/tours/pricing.py` | The only place that changes a price. "Use" goes through it too |

Tables: `price_suggestions` (one open one per date at most) and `price_lowest`. A price change that came
from a suggestion has its id in `price_changes.suggestion_id`.

## The rules

"Sold" counts accepted and completed bookings only.

| Rule | When | Change |
|---|---|---|
| `filling_fast` | 70% sold, 14 days or more left, 2 bookings or more | +10% |
| `filling_early` | 50% sold, 30 days or more left, 2 bookings or more | +5% |
| `many_left` | under 20% sold and under 20% held by requests, 14 days or fewer left | -10% |
| `below_similar`, `above_similar` | more than 15% away from similar tours | +5%, -5% |

Similar tours have the same destination, category and length band (1, 2 to 3, 4 to 7, or 8 days and more).
Each other provider counts once, and there must be at least 5 of them.

There is no suggestion when no places are left, when the date starts in less than 3 days, when its price
changed in the last 7 days, or when the provider dismissed a change in the same direction in the last 14.
A price moves at most 15% from what it was 30 days ago, and never below the provider's lowest price.
It ends in whole dollars, in steps of $5 from $50 and of $10 from $200. A very cheap tour may get none,
because one step is already too much.

These numbers are starting guesses. **When you change one, change `VERSION` in the same file:** each
saved suggestion says which rules made it.

## What happens to a suggestion

A tour gets them for its next 100 open dates. One is `open` when it is made. It ends (`expired`) after 48 hours, earlier when it would no longer be allowed, or when
asking again gives another answer. "Use" works everything out again under the tour's lock: if the answer
is now another one, nothing changes and the provider gets `409 SUGGESTION_OUTDATED`. The scheduled run
(`price_suggestions`) ends the ones nobody answered and deletes all after 25 months.

## The results

Admin → Pricing (`GET /api/v1/admin/pricing/report?days=90`) shows the suggestions made in the last so many days:

- how many are open, used, dismissed or ended, also per reason, and why providers said no;
- for used and dismissed ones, higher and lower prices apart: accepted bookings per date and day in the
  14 days before and after the answer, and how full the dates were that have started.

**It shows what happened next, not what a suggestion caused.** Prices often go up because a date already
sells well. How it counts:

- A booking counts at the moment the traveler asked, if it is now accepted, completed or a no-show. One
  that was cancelled later doesn't, and older bookings had more time for that. One that still waits for its
  answer or its payment doesn't count yet.
- The time before begins when the date was made, if that is less than 14 days before the answer. The
  time after ends when the date starts. Bookings and days are added up over all suggestions, and then divided.
- Before and after are about the same suggestions: those whose time after the answer is over.
- A date that sells out gets no more bookings, but its time after still runs for 14 days. So the number
  after can fall even when a date sold well: look at the places sold too.
- Two answers for one date within 14 days share some days, and a booking then counts for both.
- A date with two answers of the same kind counts once among the past dates.
- Under 20 suggestions (or dates) there is no average.

## When a model could help

The first check makes sense at about **300 answered suggestions and 500 bookings, with several prices for
the same tours**. That threshold is a guess. Admin → Pricing shows only the first number (used and
dismissed together, for up to 365 days); the other two need a look at the database. A simple model would learn that higher prices sell more, because prices go up when demand is high. One way
around that is to use the suggestions themselves and the time until providers follow them, which is why
each suggestion is saved with the time of its answer
([the spec, "When AI comes in"](../superpowers/specs/2026-12-24-pricing-design.md)). A model would then join as
one more rule: the limits, the reasons and the provider's decision stay as they are.

## Using the engine in another project

The engine has no word about tours. Another project installs the same file and brings its own pack:

1. **Facts:** a frozen data class with at least `price` and `currency`.
2. **Rules:** functions that read the facts and give a `Signal` (a code and a percentage) or `None`.
   Rules in one group exclude each other, and the groups are added up.
3. **Limits, blocks and steps:** the allowed range, what stops a suggestion, and how prices are rounded.
4. **Messages:** one sentence for each code.

Put them in a `Policy` and call `recommend(facts, policy, now)`. The answer is a `Suggestion` or a
`NoSuggestion` with its reason. Collecting the facts, saving suggestions and changing prices stay in that
project. `app/pricing_config.py` is the pack for tours, and the
[engine's README](https://github.com/ARasheed21/pricing-engine#readme) has a small shop as an example.

## Switching it off

Admin → Settings → "Price suggestions". The dates page then shows none and "Use" is refused. Prices that
providers already took from a suggestion stay.

## A new version of the engine

Release it in its own repository, then `uv add "pricing-engine @ <address of the wheel>"` in `backend/`. The
lock file keeps the file's checksum, so a replaced file doesn't install.
