"""A small shop's worth of filters, so that the core is tested without the marketplace."""

from app.search.reading import AT_LEAST, AT_MOST
from app.search.types import Choice, Filter

DOLLARS = ("$", "usd", "us$", "dollars", "dollar", "bucks", "دولار")
OTHER_MONEY = ("egp", "€", "eur", "euros", "£", "جنيه", "canadian dollars", "c$", "try")
DAYS = ("days", "day", "ايام", "يوم")
DAY_WORDS = (("day trip", 1), ("weeks", 7), ("week", 7), ("يومين", 2), ("اسبوع", 7))

FILTERS = (
    Filter("max_price", "at_most", "Highest price.", units=DOLLARS, other_units=OTHER_MONEY,
           before=(*AT_MOST, "budget"), high=1_000_000),
    Filter("min_price", "at_least", "Lowest price.", units=DOLLARS, other_units=OTHER_MONEY,
           before=AT_LEAST, plain=False, high=1_000_000),
    Filter("max_days", "at_most", "Most days.", units=DAYS, multiples=DAY_WORDS, low=1, high=365,
           whole=True),
    Filter("min_days", "at_least", "Fewest days.", units=DAYS, multiples=DAY_WORDS, plain=False,
           low=1, high=365, whole=True),
    Filter("group_size", "at_least", "People.", units=("people", "persons", "adults", "اشخاص"),
           before=("for", "family of", "group of"), low=1, high=1000, whole=True),
    Filter("min_rating", "at_least", "Stars.", units=("stars", "star"),
           other_units=("star hotel", "stars hotel"), before=("rated",), low=1, high=5),
    Filter("month", "month", "Month."),
    Filter("destination", "lookup", "Place."),
    Filter("category", "lookup", "Kind.", named_only=True),
    Filter("size", "one_of", "Size.", named_only=True,
           choices=(Choice("small", "Small group", ("small",)), Choice("big", "Big group"))),
    Filter("features", "any_of", "Features.", choices=(
        Choice("family_friendly", "Family-friendly", ("family", "kids", "للعائلات")),
        Choice("hotel_pickup", "Hotel pickup", ("pickup", "pick-up")),
        Choice("airport_pickup", "Airport pickup"),
        Choice("wheelchair_accessible", "Wheelchair accessible", ("wheelchair",)),
    )),
)  # fmt: skip

NAMES = {
    "destination": {"luxor": "luxor", "cairo": "cairo", "sharm el sheikh": "sharm-el-sheikh"},
    "category": {"adventure": "adventure", "water sports": "water-sports"},
}


async def resolve(name: str, text: str) -> str | None:
    return NAMES[name].get(text.lower())
