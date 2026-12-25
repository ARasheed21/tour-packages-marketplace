"""The rules behind the price suggestions for tour dates (pricing design, "The rules for tours").

The numbers are starting guesses, not measured values. Change VERSION together with any of them:
each saved suggestion says which rules made it."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from pricing_engine import Band, Policy, Signal, Step

VERSION = "2026-12-25"

TOO_CLOSE = timedelta(days=3)
SETTLE = timedelta(days=7)  # after a price change
DISMISSED = timedelta(days=14)  # a dismissed direction waits this long

FAST_SOLD, FAST_DAYS, FAST = 70, 14, Decimal(10)
EARLY_SOLD, EARLY_DAYS, EARLY = 50, 30, Decimal(5)
MIN_BOOKINGS = 2  # one large group says little about demand
FEW_SOLD, FEW_DAYS, FEW = 20, 14, Decimal(-10)

SIMILAR_GAP = 15  # percent
SIMILAR = Decimal(5)
MIN_PROVIDERS = 5  # other ones: fewer could be told apart

MAX_CHANGE = 15  # percent, from the price of REFERENCE ago
REFERENCE = timedelta(days=30)
MAX_PRICE = Decimal("99999999.99")  # what the database has room for


@dataclass(frozen=True)
class TourFacts:
    """One date of a tour. `sold` and `bookings` count accepted and completed bookings, so
    requests that wait for an answer can't push a price up."""

    price: Decimal
    currency: str
    capacity: int
    places_left: int
    sold: int
    bookings: int
    starts_at: datetime
    changed_at: datetime | None  # None: not within REFERENCE
    reference_price: Decimal
    lowest_price: Decimal | None
    similar_price: Decimal | None
    similar_providers: int


# --- what stops a suggestion -----------------------------------------------------------


def _sold_out(facts: TourFacts, now: datetime) -> str | None:
    return "sold_out" if facts.places_left <= 0 else None


def _too_close(facts: TourFacts, now: datetime) -> str | None:
    return "too_close" if facts.starts_at - now < TOO_CLOSE else None


def _changed_recently(facts: TourFacts, now: datetime) -> str | None:
    recent = facts.changed_at is not None and now - facts.changed_at < SETTLE
    return "changed_recently" if recent else None


# --- the rules -------------------------------------------------------------------------


def _places(code: str, percent: Decimal, facts: TourFacts, days: int) -> Signal:
    values = {"sold": facts.sold, "capacity": facts.capacity, "days": days}
    return Signal(code, percent, values)


def _filling(facts: TourFacts, now: datetime, sold: int, days: int) -> bool:
    enough = facts.sold * 100 >= facts.capacity * sold and facts.bookings >= MIN_BOOKINGS
    return enough and (facts.starts_at - now).days >= days


def _filling_fast(facts: TourFacts, now: datetime) -> Signal | None:
    if not _filling(facts, now, FAST_SOLD, FAST_DAYS):
        return None
    return _places("filling_fast", FAST, facts, (facts.starts_at - now).days)


def _filling_early(facts: TourFacts, now: datetime) -> Signal | None:
    if not _filling(facts, now, EARLY_SOLD, EARLY_DAYS):
        return None
    return _places("filling_early", EARLY, facts, (facts.starts_at - now).days)


def _many_left(facts: TourFacts, now: datetime) -> Signal | None:
    # Places that requests or unpaid bookings hold are not left, though they aren't sold yet.
    taken = max(facts.sold, facts.capacity - facts.places_left)
    days = (facts.starts_at - now).days
    if taken * 100 >= facts.capacity * FEW_SOLD or days > FEW_DAYS:
        return None
    return _places("many_left", FEW, facts, days)


def _similar_price(facts: TourFacts) -> Decimal | None:
    return facts.similar_price if facts.similar_providers >= MIN_PROVIDERS else None


def _about(price: Decimal, currency: str) -> str:
    """$150 for 149.80, but $9.45 as it is."""
    whole = price >= 10
    amount = price.quantize(Decimal(1) if whole else Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"${amount:,}" if currency == "USD" else f"{amount:,} {currency}"


def _below_similar(facts: TourFacts, now: datetime) -> Signal | None:
    similar = _similar_price(facts)
    if similar is None or facts.price * 100 >= similar * (100 - SIMILAR_GAP):
        return None
    return Signal("below_similar", SIMILAR, {"similar": _about(similar, facts.currency)})


def _above_similar(facts: TourFacts, now: datetime) -> Signal | None:
    similar = _similar_price(facts)
    if similar is None or facts.price * 100 <= similar * (100 + SIMILAR_GAP):
        return None
    return Signal("above_similar", -SIMILAR, {"similar": _about(similar, facts.currency)})


# --- the limits ------------------------------------------------------------------------


def _max_change(facts: TourFacts, now: datetime) -> Band:
    before = facts.reference_price
    low, high = (before * (100 + change) / 100 for change in (-MAX_CHANGE, MAX_CHANGE))
    return Band("max_change", low=low, high=min(high, MAX_PRICE))


def _lowest_price(facts: TourFacts, now: datetime) -> Band | None:
    return None if facts.lowest_price is None else Band("lowest_price", low=facts.lowest_price)


TOUR_PRICING = Policy[TourFacts](
    version=VERSION,
    blocks=(_sold_out, _too_close, _changed_recently),
    groups=((_filling_fast, _filling_early, _many_left), (_below_similar, _above_similar)),
    limits=(_max_change, _lowest_price),
    steps=(
        Step(below=Decimal(50), size=Decimal(1)),
        Step(below=Decimal(200), size=Decimal(5)),
        Step(below=None, size=Decimal(10)),
    ),
    messages={
        "sold_out": "No places are left.",
        "too_close": "It starts in less than 3 days.",
        "changed_recently": "The price changed in the last 7 days.",
        "dismissed_recently": "You dismissed a change like this in the last 14 days.",
        "filling_fast": "{sold} of {capacity} places are sold with {days} days left.",
        "filling_early": "{sold} of {capacity} places are sold with {days} days left.",
        "many_left": "{sold} of {capacity} places are sold with {days} days left.",
        "below_similar": "Similar tours cost about {similar}.",
        "above_similar": "Similar tours cost about {similar}.",
        "no_rule": "Nothing to change now, or not enough bookings to tell yet.",
        "cancelled_out": "The reasons for a higher and a lower price cancel each other out.",
        "limit": "It can't move further now: at most 15% in 30 days, and not under your lowest "
        "price.",
        "too_small": "The price is about right.",
    },
)
