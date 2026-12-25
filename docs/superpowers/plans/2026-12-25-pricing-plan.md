# Pricing Recommendations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (or superpowers:subagent-driven-development) to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking. If the superpowers plugin is not in the session, clone https://github.com/obra/superpowers and read the SKILL.md files.

**Status:** Ahmed approved the design with all five defaults on 2026-12-25. Nothing is built.

**Goal:** Providers can change live prices and price single dates, then get rule-based price suggestions with reasons, which they use or dismiss, and an admin sees what happened next.

**Architecture:** One module, `tours/pricing.py`, answers "what does this date cost" for search, booking and analytics. A separate package, `pricing-engine`, turns facts into a suggestion and touches no database or network. `modules/pricing` in the marketplace collects the facts, saves suggestions and answers, and applies a used one through the same function as a normal price edit.

**Tech stack:** as before (Python 3.12, FastAPI, SQLAlchemy 2 async, Alembic, React, TanStack Query). The only new marketplace dependency is our own `pricing-engine`, which has no runtime dependencies. The engine's tests use `hypothesis`.

**Spec:** Claude Doc "Pricing recommendations: first version design", https://claude.ai/artifact/NEWHwitbCmve1GddhLs2rz. PE1 copies it to `docs/superpowers/specs/2026-12-24-pricing-design.md` and this plan to `docs/superpowers/plans/`. Checked against main `465a303`. Updated 2026-12-25. PR 62 (`273a3dd`) used migration 0032, so PE1 has 0033 and PE3 has 0034.

## Global constraints

- All constraints of the earlier plans still apply: layers, error envelope, UTC storage, `Decimal` money and no floats, no typed text in the audit log, generated files up to date.
- Lock order: provider → tour → date → booking → payment. Bookings hold the tour with a **shared** lock. Anything that writes to the tour's row takes the full lock from the start and never upgrades a shared one. Price suggestions come after the date: whoever changes them for a tour locks the tour first.
- A booking never writes `tours.from_price`.
- Two versions run side by side at each deploy: new columns are nullable, new response fields are optional.
- No code outside `tours/pricing.py` reads `Tour.price_per_person` to decide what a traveler pays or sees.
- Suggestions: at most 15% from the price of 30 days ago, 48 hours long, none within 3 days of the start or 7 days after a price change, and a dismissed direction waits 14 days.
- Other providers: public prices only, at least 5 of them, never a name, and never their bookings or places.
- The engine never writes a price, and ignoring a suggestion changes nothing else.
- Backend commands run in `backend/`, website commands in `frontend/`. After API changes: `uv run python scripts/export_openapi.py`, `uv run python scripts/export_docs.py`, then `npm run api:types`.
- One PR and one new thread per phase. Then stop for Ahmed's test.

## The full review before every merge

Ahmed's standing rule from 2026-12-25: every new service, feature and bug fix gets a full code review. Each phase ends with these steps, and is not done without them:

- [ ] The whole suite, `ruff`, `mypy`, lint, type check, website tests and journeys pass.
- [ ] A fresh reviewer gets the diff, this plan, the spec and the Review focus below, using superpowers:requesting-code-review. It checks correctness, best practices, edge cases, locks and races, access to other people's data, migrations in both directions, query plans on a filled database, accessibility and missing tests.
- [ ] Every Critical and Important finding is fixed, starting with a test that fails. Minor ones are listed for Ahmed.
- [ ] The thread says what the review found and what was fixed. Unfixed security findings stay out of the public repository.
- [ ] CI is green, Ahmed says go, then merge.

## Review focus

1. **A booking at the same moment as a price change:** it gets the old price, the new price or `PRICE_CHANGED`, never a mix and never a deadlock (PE1.3, PE1.4).
2. **A page that is up to 60 seconds old, or an old browser tab, after a date got its own price:** the booking is refused with the right new price, not charged differently (PE1.4).
3. **A tour with no open date, only sold-out dates, or a cleared price:** it still sorts, filters and shows a price, and paging never skips or repeats (PE1.2).
4. **A provider who just doubled or halved the price by hand:** no suggestion points the wrong way (PE2.2).
5. **"Use" pressed twice, in two tabs, or after a new booking:** one price change, and the second press gets a clear answer (PE3.4).

---

# Phase PE1: prices can change (`feat/pricing-1-prices`, migration 0033)

### PE1.1 Columns, price log and one price module

**Files:** create `app/modules/tours/pricing.py`, `migrations/versions/0033_prices.py`, `tests/integration/test_tour_pricing.py`, `tests/integration/test_prices_migration.py`; modify `app/modules/tours/models.py`, `tests/factories.py`.

**Interfaces, produces:**

```python
# tours/models.py
Tour.from_price: Decimal | None            # Numeric(10, 2)
TourDate.price_per_person: Decimal | None  # Numeric(10, 2), > 0; None: the tour's price
class PriceChange:  # price_changes: id, tour_id, tour_date_id | None, old_price | None, new_price | None, actor_id | None, created_at
    # created_at: clock_timestamp() while the tour's lock is held, never now()

# tours/pricing.py
LISTED_PRICE: ColumnElement[Decimal]       # coalesce(Tour.from_price, Tour.price_per_person)
DATE_PRICE: ColumnElement[Decimal]         # coalesce(TourDate.price_per_person, Tour.price_per_person)
def price_of(tour: Tour, date: TourDate) -> Decimal
def listed_price(tour: Tour) -> Decimal | None
async def price_at(session, tour: Tour, date: TourDate, at: datetime) -> Decimal
async def last_change(session, tour: Tour, date: TourDate) -> datetime | None
async def refresh_from_price(session, tour: Tour, now: datetime) -> None   # caller holds the tour's full lock
```

- `price_at` works back from the log. At each level, the value at a time is the `old_price` of the earliest change after it, or the current value when there is none. The date's value wins, and `None` falls through to the tour's. For a date newer than `at`, it uses the date's `created_at`.
- `price_changes.created_at` is the moment of the change, taken after the tour's full lock (`clock_timestamp()`, also as the column's default). The usual `now()` is the start of the transaction: of two changes that overlap, the later one can then have the earlier time, and `price_at` gives a wrong price.
- `last_change` looks at the date's changes, and also at the tour's while the date has no price of its own.
- `from_price` is the lowest `DATE_PRICE` of open dates that haven't started and have places left, or the tour's price when there is none.
- Indexes: `price_changes (tour_id, created_at)` and `(tour_date_id, created_at)`. The migration fills `from_price = price_per_person`. Foreign keys to the tour and date cascade.

- [ ] **Step 1: Write the failing tests.** Names and assertions:

```python
async def test_a_date_without_a_price_costs_what_the_tour_costs      # price_of == Decimal("50.00")
async def test_a_dates_own_price_wins                                # tour 50, date 80 -> 80
async def test_from_price_is_the_lowest_that_can_be_booked
    # tour 50; dates: own 40 closed, own 41 past, own 42 sold out, own 60 open -> from_price == 60
async def test_from_price_without_an_open_date_is_the_tours_price    # -> 50
async def test_the_price_at_an_earlier_time_comes_from_the_log
    # tour 50 -> 60 ten days ago, date None -> 80 five days ago, date made 60 days ago:
    # price_at(-30d) == 50, price_at(-7d) == 60, price_at(now) == 80
async def test_a_newer_date_starts_with_its_first_price
    # date made 3 days ago with 70, changed to 90 yesterday: price_at(-30d) == 70
async def test_a_tour_change_counts_only_for_dates_that_follow_it    # last_change is None for a date with its own price
```

- [ ] **Step 2:** `uv run pytest tests/integration/test_tour_pricing.py -q`. Expected: import error for `app.modules.tours.pricing`.
- [ ] **Step 3:** Write the migration, models and module. Migration test: up, down, up on a database with tours, and `from_price` equals the price afterwards.
- [ ] **Step 4:** Run both test files. Expected: all pass. Commit `Add prices per date and a price log`.

### PE1.2 Search and pages show the "from" price

**Files:** modify `tours/browse.py`, `tours/schemas.py`, `tests/integration/test_public_tours.py`.

**Interfaces, produces:** `TourCardOut.from_price`, `PublicTourOut.from_price`, `PublicTourDateOut.price_per_person` (the date's effective price), `TourDateOut.price_per_person` (own, may be null) and `TourDateOut.effective_price`. `price_per_person` on tours keeps its meaning.

- `_Order` gets the sort expression and a function that reads the value from a row, because `LISTED_PRICE` has no column key. The price sorts and both price filters use `LISTED_PRICE`.

- [ ] **Step 1: Failing tests:**

```python
async def test_price_sort_and_filters_use_the_from_price
    # A: tour 50, from 90; B: tour 80, from 80. price_asc -> [B, A]; max_price=85 -> [B]
async def test_paging_by_price_shows_every_tour_once    # 5 tours, 2 of them equal, from_price None on one; limit=2
async def test_public_dates_carry_their_price           # tour 50, date own 80 -> "80.00"; the other "50.00"
```

- [ ] **Step 2:** Run them, expect failures. **Step 3:** Implement. **Step 4:** Run `tests/integration/test_public_tours.py`, expect all to pass. Compare the query plan of `price_asc` before and after on 5,000 tours, and add an index on the expression only if it needs one. Commit.

### PE1.3 Changing prices

**Files:** modify `tours/service.py`, `tours/workflow.py`, `tours/repository.py`, `tours/router.py`, `tours/schemas.py`; create `tests/integration/test_live_prices.py`; modify `tests/integration/test_tour_locks.py`, `frontend/src/features/admin/audit/describe.ts`.

**Interfaces, produces:**

```python
# PUT /provider/tours/{tour_id}/price, body TourPriceChoice(price_per_person: Price) -> TourOut
async def TourService.set_price(user: User, tour_id: UUID, price: Decimal) -> Tour
# PATCH /provider/tour-dates/{id}: TourDateUpdate.price_per_person: Price | None, null clears it
# POST /provider/tours/{id}/dates: TourDateCreate.price_per_person: Price | None = None
# tours/pricing.py, used by both and later by suggestions; the caller holds both full locks:
async def set_date_price(session, tour: Tour, date: TourDate, price: Decimal | None, actor_id: UUID) -> bool
```

- `set_price` is allowed in the states of `POLICY_CHOICE`. `TourService.update`, for tours that are offline, writes the log too once the tour has been published.
- `lock_own_date` gets `exclusive: bool`. Both forms keep `of=Tour` in the first query: sharing the date's lock there makes two edits of one date deadlock (fixed in PR 62, `test_tour_locks.py`). The provider's date edits lock the tour fully, because price, places, status and new dates can all move `from_price`. `move_date` for admins does too.
- Every one of these calls ends with `refresh_from_price` before the commit. So does every change that publishes a tour (`apply_action`: an approval, or publishing again): its dates can pass or sell out while it is offline, and the scheduled correction looks at published tours only.
- The same price again writes nothing. Audit actions: `tour.price_changed` and `tour_date.price_changed`, with changes `{"price_per_person": ["50.00", "60.00"]}`.
- A price can't change on a date that has started: 409 `TOUR_DATE_PASSED`.

- [ ] **Step 1: Failing tests:**

```python
@pytest.mark.parametrize("status", TourStatus)
async def test_a_live_price_changes_without_a_new_approval
    # pending_review, hidden, archived -> 409 TOUR_NOT_EDITABLE and no log row; others -> 200, status unchanged, one log row, one audit event
async def test_the_same_price_writes_nothing
async def test_a_date_gets_and_loses_its_own_price       # 80, then null: effective_price "80.00", then "50.00"; two log rows
async def test_closing_the_cheapest_date_moves_the_from_price
async def test_a_started_date_keeps_its_price            # 409 TOUR_DATE_PASSED
async def test_another_providers_tour_and_date_are_404
async def test_editing_an_offline_tour_logs_its_price
async def test_publishing_again_brings_the_from_price_up_to_date   # the cheapest date passed while the tour was offline
async def test_a_price_change_waits_for_a_booking_in_progress      # test_tour_locks.py
async def test_overlapping_changes_are_logged_in_their_real_order  # test_tour_locks.py: the one that began first gets the lock second; 50 -> 60 -> 70, price_at agrees
async def test_two_date_edits_at_once_leave_the_right_from_price   # test_tour_locks.py, sessions fixture, both via asyncio.gather
```

- [ ] **Step 2:** Run, expect failures. **Step 3:** Implement. **Step 4:** Run the three test files, expect all to pass. Commit.

### PE1.4 Booking and analytics use the date's price

**Files:** modify `bookings/service.py` (`create`), `app/integrations/analytics.py` (`TourSubjects`, `OfferSource`), `tests/factories.py` (`make_booking`), `scripts/seed.py`, `scripts/serve_journeys.py`; tests in `test_live_prices.py`, `test_analytics.py`.

- `create` takes `price = price_of(tour, date)` once, and uses it for the check, the error details, the total and `unit_price`.
- In analytics, an event that names a date gets `DATE_PRICE`; one that names only the tour gets `LISTED_PRICE`, which is what the page showed. Offer history stores `DATE_PRICE`.

- [ ] **Step 1: Failing tests:**

```python
async def test_a_booking_costs_what_its_date_costs       # date 80, 2 travelers: unit 80.00, total 160.00
async def test_a_traveler_who_saw_the_tours_price_is_told_the_dates   # sends 50.00 -> 409 PRICE_CHANGED, details price "80.00", nothing booked
async def test_a_booking_keeps_its_price_after_a_change
async def test_a_repeated_request_after_a_price_change_returns_the_booking   # same Idempotency-Key
async def test_prices_change_while_travelers_book
    # like test_a_policy_change_while_travelers_book: 6 bookings around one change; each unit_price equals the price it sent, or PRICE_CHANGED
async def test_offer_history_has_the_dates_price         # test_analytics.py
async def test_a_quote_at_the_dates_price_is_current     # price_current is True
```

- [ ] **Step 2:** Run, expect failures. **Step 3:** Implement. **Step 4:** Run `test_live_prices.py`, `test_bookings.py`, `test_booking_races.py`, `test_analytics.py`, `test_payments.py`. Expect all to pass. Commit.

### PE1.5 The scheduled correction

**Files:** modify `tours/pricing.py`, `modules/jobs/router.py`; tests in `test_tour_pricing.py`, `test_tick.py`.

**Interfaces, produces:** `async def refresh_from_prices(sessions, now: datetime, batch: int = 200) -> int`, tick job `from_prices` before the analytics jobs.

- It finds published tours whose saved value is wrong, locks them with `skip_locked`, corrects them, and keeps `updated_at` as it was. Only wrong tours are locked, so a normal run locks nothing.

- [ ] **Step 1: Failing tests:** a cheapest date that sold out or started is corrected; a second run returns 0; a tour another session holds is skipped and corrected next time; `updated_at` doesn't change.
- [ ] **Step 2:** Run, expect failures. **Step 3:** Implement. **Step 4:** Run both files, expect all to pass. Commit.

### PE1.6 Website

**Files:** modify in `frontend/src/features`: `provider/api.ts`, `provider/tours/OwnTourPage.tsx`, `OwnTourRow.tsx`, `OwnDatesPage.tsx`; `tours/components/TourCard.tsx`, `TourDates.tsx`, `tours/TourPage.tsx`; `bookings/BookPage.tsx`, `counting.ts`, `components/BookingSummary.tsx`; `admin/tours/AdminTourRow.tsx`; `src/test/tours.ts`, `src/test/provider.ts`. Create `provider/tours/TourPrice.tsx`, `tours/price.ts`, `e2e/price.journey.ts`.

**Interfaces, produces:** `tours/price.ts`: `priceOf(tour, date?)`, `listedPrice(tour)` and `pricesDiffer(dates)`.

- [ ] **Provider:** "Change price" on a live tour. On each date: its price, "Change price", and "Use the tour's price". Adding a date has an optional price.
- [ ] **Warning** when a price goes down on a date with places taken: "Travelers who can still cancel for free may cancel and book again at the lower price."
- [ ] **Visitor:** cards and the tour page say "From $60" only when prices differ, otherwise "$60". Each date shows its price when prices differ.
- [ ] **Booking form:** price and total follow the chosen date. Before a date is chosen it shows the "from" price and no total. The new price after `PRICE_CHANGED` is kept for that date, not for the whole tour. Analytics events carry the price shown.
- [ ] **Tests:** `OwnDates.test.tsx` (set, clear, warning only when lower and places are taken), `BookPage.test.tsx` (two dates with two prices, the sent price is the chosen date's; `PRICE_CHANGED` on one date leaves the other), `TourPage.test.tsx` ("From" only when prices differ).
- [ ] **Journey:** a provider prices one date higher, a traveler books it, and the booking has that price.
- [ ] Run `npm run lint && npm run typecheck && npm test && npm run test:journeys`. Expected: all pass. Commit.

### PE1.7 Documents and review

- [ ] Copy the spec and plan, regenerate the OpenAPI file, error catalog, access matrix and website types. Add `docs/adr/0014-prices.md`. Rollback runbook: an older version ignores prices per date, so clear them before rolling back past this release.
- [ ] **The full review before every merge** (above).

**Ahmed's test:** change a live tour's price and see it at once in the provider area and within a minute on the site. Give one date a higher price, book it as a traveler, and compare the total. Close the cheapest date and see "From" change.

---

# Phase PE2: the engine (new repository `pricing-engine`)

I can only create the repository as private. Ahmed then makes it public once: repository **Settings → General → Danger Zone → Change visibility**. Until then PE3 can't install it.

### PE2.1 Repository and types

**Files:** `pyproject.toml` (no runtime dependencies, `requires-python = ">=3.12"`), `src/pricing_engine/__init__.py`, `types.py`, `py.typed`, `README.md`, `LICENSE` (MIT), `.github/workflows/ci.yml` (ruff, mypy strict, pytest).

**Interfaces, produces:**

```python
class HasPrice(Protocol):  price: Decimal; currency: str    # as read-only properties, so frozen data classes fit
@dataclass(frozen=True) class Signal:  code: str; percent: Decimal; values: Mapping[str, str | int]
@dataclass(frozen=True) class Band:    code: str; low: Decimal | None = None; high: Decimal | None = None
@dataclass(frozen=True) class Step:    below: Decimal | None; size: Decimal        # None: everything above
type Rule[F]  = Callable[[F, datetime], Signal | None]
type Block[F] = Callable[[F, datetime], str | None]
type Limit[F] = Callable[[F, datetime], Band | None]
@dataclass(frozen=True) class Policy[F: HasPrice]:
    version: str; blocks: tuple[Block[F], ...]; groups: tuple[tuple[Rule[F], ...], ...]
    limits: tuple[Limit[F], ...]; steps: tuple[Step, ...]; messages: Mapping[str, str]
    min_change_percent: Decimal = Decimal(3); lasts: timedelta = timedelta(hours=48)
@dataclass(frozen=True) class Reason:  code: str; percent: Decimal; message: str
@dataclass(frozen=True) class Suggestion:
    price: Decimal; current: Decimal; currency: str; reasons: tuple[Reason, ...]; limited_by: tuple[str, ...]
    evidence: Literal["good", "limited"]; engine_version: str; policy_version: str; expires_at: datetime
@dataclass(frozen=True) class NoSuggestion:  reason: str; message: str
class PolicyError(ValueError)
```

- `Policy` refuses, when it is made: steps that aren't ascending or don't end with `below=None`, sizes of 0 or less, and missing messages for the engine's own codes `no_rule`, `cancelled_out`, `limit` and `too_small`.

- [ ] Write a failing test for each refusal, then the types, then run `uv run pytest -q` and `uv run mypy`. Expected: all pass. Commit.

### PE2.2 `recommend`

**Files:** `src/pricing_engine/recommend.py`, `tests/test_recommend.py`, `tests/test_properties.py`, `tests/shop.py`.

**Interfaces, produces:** `def recommend[F: HasPrice](facts: F, policy: Policy[F], now: datetime) -> Suggestion | NoSuggestion`

The order, which the signature doesn't determine:

1. A current price of 0 or less, or a `now` without a time zone, raises `ValueError`. The first block that returns a code ends it.
2. In each group the first rule that answers counts. None: `no_rule`. A sum of 0: `cancelled_out`.
3. `target = price * (100 + sum) / 100`. The range is all bands together, then only the side the sum points to: a raise uses `[max(low, price), high]`, a cut `[low, min(high, price)]`. Empty: `limit`.
4. Clamp. The step size comes from the clamped price. Round half up; outside the range, go one step back into it; still outside: `limit`.
5. Under `min_change_percent` of the current price: `too_small`.
6. `limited_by` has the codes of the bands that moved the target. Evidence is `good` when two or more groups answered in the same direction.

- [ ] **Step 1: Failing tests.** A policy with the tour numbers and steps 1 below 50, 5 below 200, 10 above. The values come from the trial script behind the design:

| Price | Sum | 30-day price | Lowest | Expected |
| --- | --- | --- | --- | --- |
| 120 | +10 and +5 | 120 | 90 | 135, `limited_by` empty, `good` |
| 120 | +10 and +5 | 125 | 90 | 140 |
| 180 | +10 and -5 | 180 | none | 190, `limited` |
| 80 | -10 | 80 | 75 | 75, `limited_by` the lowest price |
| 200 | +10 | 100 | none | `limit` |
| 120 | +5 and -5 | 120 | none | `cancelled_out` |

- [ ] **Step 2: Property tests** with `hypothesis`, over prices from 0.01 to 99,999,999.99: a suggestion is inside every band, a raise is above and a cut below the current price, the change is at least 3%, the price is above 0 with at most 2 decimals, and the same input gives an equal result.
- [ ] **Step 3: The shop pack** in `tests/shop.py`: stock, cost and sales speed, with a minimum margin as a limit. One raise, one cut and one stop at the margin. A test checks that no file in `src/` contains "tour", "hotel" or "booking".
- [ ] **Step 4:** Run, expect failures, implement, run again, expect all to pass. Commit.

### PE2.3 Release and review

- [ ] `.github/workflows/release.yml`: a tag `v*` that matches the version builds the wheel, installs it in an empty environment, imports it, and attaches it to a GitHub release.
- [ ] README: the shop as a worked example, what the engine doesn't do (save, collect, decide), and how to install a version.
- [ ] **The full review before every merge**, then tag `v0.1.0`.

**Ahmed's test:** read the README example and see the green checks and the release file.

---

# Phase PE3: suggestions (`feat/pricing-3-suggestions`, migration 0034)

### PE3.1 The tour rules

**Files:** create `app/pricing_config.py`, `tests/unit/test_pricing_config.py`; modify `pyproject.toml`, `uv.lock` (`[tool.uv.sources]` with the wheel's address), `backend/Dockerfile` only if the build needs it.

**Interfaces, produces:**

```python
@dataclass(frozen=True) class TourFacts:
    price: Decimal; currency: str; capacity: int; places_left: int; sold: int; bookings: int
    starts_at: datetime; changed_at: datetime | None; reference_price: Decimal
    lowest_price: Decimal | None; similar_price: Decimal | None; similar_providers: int
TOUR_PRICING: Policy[TourFacts]     # version "2026-12-25"
```

- `sold` and `bookings` count accepted and completed bookings. Percentages and days are the ones in the spec's table, in named constants at the top.
- Blocks: `sold_out` (`places_left <= 0`), `too_close` (under 3 days), `changed_recently` (under 7 days). Bands: `max_change` (15% around `reference_price`) and `lowest_price`.

- [ ] **Step 1: Failing tests** on both sides of every number: 69% and 70% sold; 13 and 14 days; 49% and 50%; 29 and 30 days; 19% and 20%; 1 and 2 bookings; 14 and 15 days for the cut; 4 and 5 providers; 15% and just over; 2 days 23 hours and 3 days; 6 days 23 hours and 7 days. Also: the spec's example gives 135 with the sentences "15 of 20 places are sold with 21 days left." and "Similar tours cost about $150."
- [ ] **Step 2:** Run, expect failures. **Step 3:** Implement. **Step 4:** Run, expect all to pass. Build the Docker image, which proves that Railway can install the engine. Commit.

### PE3.2 Collecting the facts

**Files:** create `app/integrations/pricing.py`, `tests/integration/test_pricing_facts.py`.

**Interfaces, produces:** `async def tour_facts(session, tour: Tour, dates: Sequence[TourDate], now: datetime) -> dict[UUID, TourFacts]`

- A fixed number of queries, however many dates there are. The price log is read once for the tour, and `price_at` gets a version that works on loaded rows.
- Similar tours: `visible(...)`, same destination and category, same length band (1, 2–3, 4–7, 8+), other providers. Per provider the median of `LISTED_PRICE / duration_days`, then the median over providers, times this tour's days, to the cent. Under 5 providers: `similar_price` is `None`.

- [ ] **Step 1: Failing tests:** waiting, rejected and cancelled bookings aren't sold; own, hidden, unpublished and suspended providers' tours don't count; one provider with 20 tours counts once; 4 providers give `None`, 5 give the median; a 2-day and a 3-day tour are compared by day; 1 and 100 dates need the same number of queries.
- [ ] **Step 2:** Run, expect failures. **Step 3:** Implement. **Step 4:** Run, expect all to pass. Commit.

### PE3.3 Saving, listing and dismissing

**Files:** create `app/modules/pricing/{__init__,models,schemas,service,router}.py`, `migrations/versions/0034_price_suggestions.py`, `tests/integration/test_price_suggestions.py`; modify `models_registry.py`, `main.py`, `rate_policies.py`, `settings/schemas.py`, `modules/jobs/router.py`.

**Interfaces, produces:**

```python
class PriceSuggestion:  # price_suggestions
    # id, tour_id, tour_date_id, provider_id, current_price, suggested_price, currency, reasons jsonb, evidence,
    # facts jsonb, engine_version, policy_version, status, dismiss_reason, created_at, answered_at, expires_at
class PriceLowest:      # price_lowest: tour_id (primary key), lowest_price
# price_changes gets suggestion_id, SET NULL when the suggestion is deleted, with an index

# POST /provider/tours/{id}/price-suggestions -> {enabled, lowest_price, items: [{tour_date_id, suggestion | null, none: {reason, message} | null}]}
# POST /provider/price-suggestions/{id}/dismiss, body {reason: too_high | too_low | wrong_time | other | null} -> 204
# PUT  /provider/tours/{id}/lowest-price, body {lowest_price: Price | null} -> 204
```

- At most one `open` suggestion per date, through a partial unique index. Requests for one tour run one after another: each takes the tour's full lock before it reads or writes a suggestion, as `use` does. In another order, listing and using at the same moment deadlock, because a new suggestion's foreign key also locks the tour.
- `price_changes.suggestion_id` has an index. Without it, every deleted suggestion searches the whole log.
- An open suggestion is reused when the new result has the same current price, suggested price and reason codes. Otherwise it becomes `expired` and a new one is saved.
- A direction dismissed for a date in the last 14 days gives the reason `dismissed_recently`.
- Only published tours get suggestions, for at most 100 dates, the soonest first. Setting `price_suggestions`, default on. Off: `enabled: false`, no items.
- Rate policy `PRICE_SUGGESTIONS`, 30 a minute per person.
- Tick job `price_suggestions`: marks what has ended as `expired`, and deletes what is older than 25 months. Both skip rows that somebody holds (`skip_locked`).

- [ ] **Step 1: Failing tests:**

```python
async def test_the_example_from_the_design            # 200, price "135.00", evidence "good", two reasons
async def test_asking_twice_keeps_one_suggestion
async def test_a_new_booking_replaces_the_suggestion  # the old one is expired
async def test_two_tabs_at_once_save_one              # sessions fixture, asyncio.gather
async def test_a_dismissed_direction_waits_14_days    # day 13 none, day 14 again; the other direction isn't held back
async def test_dismissing_twice_or_too_late           # used or expired -> 409 SUGGESTION_OUTDATED; dismissed -> 204
async def test_another_providers_suggestion_is_404
async def test_no_answer_names_another_provider       # no name, id or booking number of the five others in the text of the answer
async def test_the_admins_switch
async def test_the_scheduled_run_ends_and_deletes
```

- [ ] **Step 2:** Run, expect failures. **Step 3:** Implement. **Step 4:** Run, expect all to pass, also `test_access_matrix.py` and both migration directions. Commit.

### PE3.4 Using a suggestion

**Files:** modify `modules/pricing/{service,router}.py`, `tours/pricing.py` (`set_date_price` gets `suggestion_id: UUID | None = None`); tests in `test_price_suggestions.py`.

**Interfaces, produces:** `POST /provider/price-suggestions/{id}/use -> TourDateOut`

- Under the full locks of the tour and the date, the suggestion is read again and the facts are collected again. It goes through only when it is `open`, hasn't ended, and `recommend` gives the same price from the same current price. Then `set_date_price` runs, `from_price` is refreshed and the status becomes `used`, all in one transaction.
- Anything else: 409 `SUGGESTION_OUTDATED`. A second press on a used one also gets 409, and the price has changed once.

- [ ] **Step 1: Failing tests:** using sets the date's price, one log row has the suggestion's id, and the "from" price follows; a price edit, a sold-out date, the 48 hours and a reached 3-day limit each give 409 and change nothing; two presses at once leave one change; listing and using at the same moment both finish (`sessions` fixture, `asyncio.gather`); a suspended provider gets 403.
- [ ] **Step 2:** Run, expect failures. **Step 3:** Implement. **Step 4:** Run, expect all to pass. Commit.

### PE3.5 Website, documents and review

**Files:** create `frontend/src/features/provider/tours/PriceSuggestion.tsx`, `LowestPrice.tsx`, `e2e/suggestion.journey.ts`; modify `OwnDatesPage.tsx`, `provider/api.ts`, `admin/settings/SettingsPage.tsx`, `admin/settings/labels.ts`, `features/admin/audit/describe.ts`.

- [ ] Each coming date shows the suggested price, the reasons, "Good evidence" or "Limited evidence", **Use this price** and **Dismiss**. When there is none, a short line says why. A failed request never hides the dates.
- [ ] "Use" asks first when it lowers a price on a date with places taken, with PE1's warning. After 409 the page says "This suggestion is out of date" and asks for new ones.
- [ ] One line under the title: "Suggestions use your bookings and the public prices of similar tours. You decide."
- [ ] Component tests for each state above, and a journey: suggestion, use, new price on the public page.
- [ ] Documents: `docs/pricing/README.md`, ADR 15, threat model (fake bookings, reading competitors' prices from answers), generated files.
- [ ] **The full review before every merge.**

**Ahmed's test:** fill 75% of a date that is three weeks away with accepted bookings, open the tour's dates, and use the suggestion. Then dismiss one on another date and reload.

---

# Phase PE4: results (`feat/pricing-4-results`, no migration)

### PE4.1 The report

**Files:** create `app/modules/pricing/report.py`, `tests/integration/test_pricing_report.py`; modify `modules/pricing/{router,schemas}.py`.

**Interfaces, produces:** `GET /admin/pricing/report?days=90` (1 to 366), from `async def report(session, now: datetime, days: int) -> PricingReport`:

- counts of `open`, `used`, `dismissed` and `expired`, dismiss reasons, and the same counts per reason code
- for used and for dismissed suggestions, separately for raises and cuts: accepted bookings per day in the 14 days before and after the answer, and the share of places sold for dates that have passed

The window before begins at the earliest when the date was made. The window after ends at the latest when the date starts. A suggestion counts in "after" only when its window is over. Averages appear from 20 suggestions on; below that the field is null.

- [ ] **Step 1: Failing tests:** both window edges; a date made 5 days before the answer is divided by 5; a window that isn't over is left out; 19 give null and 20 a number; an empty database gives zeros; providers get 403.
- [ ] **Step 2:** Run, expect failures. **Step 3:** Implement. **Step 4:** Run, expect all to pass. Commit.

### PE4.2 Admin page, documents and review

- [ ] `frontend/src/features/admin/pricing/PricingPage.tsx`, with a link in `AdminLayout.tsx`: the counts, the table of reasons, and before and after. It says: "This shows what happened next, not what the suggestion caused." Tests for data, too little data, empty and failed.
- [ ] `docs/pricing/README.md`: how to use the engine in another project, and the conditions from the spec for the first AI model.
- [ ] Update the status and roadmap documents.
- [ ] **The full review before every merge.**

**Ahmed's test:** open Admin → Pricing and compare the counts with the suggestions he used and dismissed.

---

## Where this plan differs from the design

- **Using a suggestion has its own call**, `POST /provider/price-suggestions/{id}/use`, instead of naming the suggestion in the date edit. Both run the same price function. Otherwise the tours module would depend on the pricing module, which already depends on tours.
- **A closed date's price can be changed** until it starts, so a provider can set it before opening the date again.
- **The lowest price has its own table and call**, so it can't slip into an answer about the tour.
