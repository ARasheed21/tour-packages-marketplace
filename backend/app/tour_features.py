"""What a provider can say about a tour, and a visitor can filter by. Adding a feature is one more
entry here and its key in the website's `features/tours/features.ts`, without a migration."""

from dataclasses import dataclass
from typing import Literal

FeatureGroup = Literal["transport", "audience", "comfort", "guide"]


@dataclass(frozen=True)
class Feature:
    key: str  # stored with each answer; never changes once used
    label: str
    group: FeatureGroup
    words: tuple[str, ...] = ()  # other ways to say it, for search


# In the order that people see. The features of a group stand together.
FEATURES: tuple[Feature, ...] = (
    Feature("hotel_pickup", "Hotel pickup", "transport",
            ("hotel pick-up", "hotel pick up", "pickup", "pick-up", "pick up")),
    Feature("hotel_dropoff", "Hotel drop-off", "transport",
            ("hotel dropoff", "hotel drop off", "drop-off", "dropoff", "drop off")),
    Feature("airport_pickup", "Airport pickup", "transport",
            ("airport pick-up", "airport pick up", "airport transfer")),
    Feature("air_conditioned", "Air-conditioned vehicle", "transport",
            ("air-conditioned", "air conditioned", "air conditioning", "a/c")),
    Feature("family_friendly", "Family-friendly", "audience",
            ("family friendly", "family", "families", "kids", "children", "child-friendly")),
    Feature("good_for_seniors", "Good for seniors", "audience",
            ("seniors", "senior", "elderly", "older people")),
    Feature("beginner_friendly", "Beginner-friendly", "audience",
            ("beginner friendly", "beginner", "beginners", "no experience")),
    Feature("solo_travelers", "Solo travelers welcome", "audience",
            ("solo", "solo traveler", "solo travelers", "traveling alone")),
    Feature("pets_allowed", "Pets allowed", "audience",
            ("pets", "pet-friendly", "pet friendly", "dog", "dogs")),
    Feature("wheelchair_accessible", "Wheelchair accessible", "comfort",
            ("wheelchair", "accessible", "step-free")),
    Feature("little_walking", "Little walking", "comfort",
            ("not much walking", "without much walking", "less walking")),
    Feature("toilets_on_the_way", "Toilets on the way", "comfort",
            ("toilet", "toilets", "restroom", "restrooms", "bathroom", "bathrooms")),
    Feature("private_tour", "Private tour", "guide",
            ("private", "just us", "only our group")),
    Feature("english_guide", "English-speaking guide", "guide",
            ("english guide", "english speaking guide", "guide in english")),
    Feature("arabic_guide", "Arabic-speaking guide", "guide",
            ("arabic guide", "arabic speaking guide", "guide in arabic")),
)  # fmt: skip

FEATURE_KEYS = frozenset(f.key for f in FEATURES)
