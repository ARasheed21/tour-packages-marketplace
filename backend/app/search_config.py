"""What a visitor can ask for in a sentence, for the search core (`app/search`)."""

from app.search.prompt import Example
from app.search.reading import AT_LEAST, AT_MOST
from app.search.types import Choice, Filter, Model
from app.tour_features import FEATURES

# Chosen with scripts/search_quality.py (docs/search/README.md). The prices are on
# https://developers.cloudflare.com/workers-ai/platform/pricing/
READER = Model("@cf/google/gemma-4-26b-a4b-it", neurons_in=9091, neurons_out=27273)
# The first one is used to search, the others are only filled. To change the model, add the new
# one, wait until all its entries have their numbers, put it first, and later remove the old one.
EMBEDDERS = (Model("@cf/google/embeddinggemma-2", neurons_in=154),)
DIMENSIONS = 768  # of every embedder here. Another number needs a migration

# The free plan has 10,000 a day, and the day changes at 00:00 UTC. Searches stop earlier, so that
# new tours still get into the index.
SEARCH_LIMIT_NEURONS = 9_000
DAY_LIMIT_NEURONS = 10_000

_DOLLARS = ("$", "us$", "usd", "dollar", "dollars", "us dollars", "bucks", "دولار", "دولارات",
            "دولار امريكي")  # fmt: skip
# A price in these is never used: we have no exchange rate, and the site shows dollars.
_OTHER_MONEY = (
    "egp", "e£", "le", "l.e.", "pound", "pounds", "egyptian pounds", "جنيه", "جنيهات", "ج.م",
    "€", "eur", "euro", "euros", "يورو", "£", "gbp", "aed", "dirham", "dirhams", "درهم", "دراهم",
    "sar", "riyal", "riyals", "ريال", "mad", "jod", "دينار", "try", "lira", "₺", "ليره", "¥", "yen",
    "₹", "inr", "rupees", "c$", "cad", "canadian dollars", "a$", "aud", "australian dollars",
)  # fmt: skip
_DAYS = ("day", "days", "يوم", "ايام", "ايام")
_DAY_WORDS = (("week", 7), ("weeks", 7), ("day trip", 1), ("day tour", 1), ("يومين", 2),
              ("يومان", 2), ("اسبوع", 7), ("اسبوعين", 14))  # fmt: skip
_PEOPLE = ("people", "persons", "person", "adults", "guests", "travelers", "travellers", "friends",
           "of us", "pax", "اشخاص", "شخص", "افراد", "فرد")  # fmt: skip
# Arabic says "two people" in one word.
_PEOPLE_WORDS = (("شخصين", 2), ("شخصان", 2), ("فردين", 2), ("فردان", 2))
_BEFORE_PEOPLE = ("for", "family of", "group of", "party of", "we are", "عائله من", "مجموعه من")

FILTERS: tuple[Filter, ...] = (
    Filter("max_price", "at_most", "Highest price per person, only when it is in US dollars.",
           units=_DOLLARS, other_units=_OTHER_MONEY, before=AT_MOST, high=1_000_000,
           other_end="min_price"),
    Filter("min_price", "at_least", "Lowest price per person, only when it is in US dollars.",
           units=_DOLLARS, other_units=_OTHER_MONEY, before=AT_LEAST, plain=False,
           high=1_000_000, other_end="max_price"),
    Filter("max_days", "at_most",
           "Length of the trip in days, or its upper limit. A day trip is 1, a week is 7.",
           units=_DAYS, multiples=_DAY_WORDS, low=1, high=365, whole=True, other_end="min_days"),
    Filter("min_days", "at_least", 'Only for "at least" or "more than" so many days.',
           units=_DAYS, multiples=_DAY_WORDS, plain=False, low=1, high=365, whole=True,
           other_end="max_days"),
    Filter("month", "month", "The month of the trip, only when the sentence names a month."),
    Filter("destination", "lookup",
           "City or area to visit, by its usual English name. Not a country, and not a guess."),
    Filter("category", "lookup", "Only when one of these is in the sentence word for word: "
           "Adventure, Water Sports, City Tours, Food and Drink.", named_only=True),
    Filter("group_size", "at_least", "How many people travel, only when the number is given.",
           units=_PEOPLE, multiples=_PEOPLE_WORDS, before=_BEFORE_PEOPLE, low=1, high=1000,
           whole=True),
    Filter("min_rating", "at_least", "Lowest rating in stars, 1 to 5.",
           units=("star", "stars", "نجوم", "نجمه"),
           other_units=("star hotel", "star hotels", "stars hotel"),
           before=("rated", "rating", "rating of", "تقييم"), low=1, high=5),
    Filter("features", "any_of", "What the visitor asks for, also in other words.",
           choices=tuple(Choice(f.key, f.label, f.words) for f in FEATURES)),
)  # fmt: skip

EXAMPLES: tuple[Example, ...] = (
    (
        "quiet beach for 3 people with their kids, max $90, lunch included",
        {"max_price": 90, "group_size": 3, "features": ["family_friendly"],
         "words": "quiet beach lunch included"},
    ),
    (
        "رحلة سفاري في مرسى علم لمدة 5 أيام في مايو 2027",
        {"max_days": 5, "month": "2027-05", "destination": "Marsa Alam", "words": "safari"},
    ),
)  # fmt: skip

IGNORED_WORDS = ("tour", "tours", "trip", "trips", "travel", "holiday", "رحله", "رحلات", "جوله")

# How near a tour has to be to a sentence to count as a match; 1 is the same direction. In the test
# searches the best right tour is at 0.66 or nearer. Without a right one the nearest is often just
# above this too: it catches one of those five. It belongs to the first of EMBEDDERS: another model
# needs another number.
MIN_CLOSENESS = 0.64
