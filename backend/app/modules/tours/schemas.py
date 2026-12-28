import datetime as dt
import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    Field,
    StrictBool,
    StringConstraints,
    WithJsonSchema,
)

from app.core.pagination import DEFAULT_LIMIT, MAX_LIMIT
from app.core.schemas import LocalTime, PatchModel, RequestModel, ResponseModel, reject_nul
from app.core.slugs import MAX_SLUG_LENGTH, SLUG_PATTERN
from app.modules.cancellation.schemas import CancellationTermsOut
from app.modules.tours.features import answers
from app.modules.tours.models import Tour, TourDate, TourDateStatus, TourImage, TourStatus
from app.modules.tours.photos import Photos
from app.modules.tours.pricing import effective_price, listed_price
from app.modules.users.models import ApprovalStatus
from app.tour_features import FEATURE_KEYS, FEATURES, FeatureGroup


def _text(max_length: int) -> StringConstraints:
    return StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length)


Title = Annotated[str, _text(160)]
ShortDescription = Annotated[str, _text(300)]
LongText = Annotated[str, _text(20_000)]
MeetingPoint = Annotated[str, _text(500)]
Items = Annotated[list[Annotated[str, _text(200)]], Field(max_length=50)]
Days = Annotated[int, Field(ge=1, le=365)]
CENTS = Decimal("0.01")


def _two_places(value: Decimal) -> Decimal:
    """Fix the exponent: "0e-99999" is a valid zero, but PostgreSQL refuses to store it."""
    return value.quantize(CENTS)


Price = Annotated[
    Decimal, Field(gt=0, max_digits=10, decimal_places=2), AfterValidator(_two_places)
]
GroupSize = Annotated[int, Field(ge=1, le=1000)]


TimeZone = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=64),
    Field(description="IANA time zone name, such as `Africa/Cairo`.", examples=["Africa/Cairo"]),
]


class TourCreate(RequestModel):
    """Only `title` is needed for a draft. Everything else can be filled in before submitting."""

    title: Title
    short_description: ShortDescription | None = None
    description: LongText | None = None
    category_id: uuid.UUID | None = None
    destination_id: uuid.UUID | None = None
    duration_days: Days | None = None
    price_per_person: Price | None = None
    max_group_size: GroupSize | None = None
    meeting_point: MeetingPoint | None = None
    included_items: Items = []
    excluded_items: Items = []
    time_zone: TimeZone | None = None
    default_start_time: LocalTime | None = Field(
        default=None,
        description="What new dates start at unless they say otherwise. 09:00 if empty.",
    )


class TourUpdate(PatchModel):
    NULLABLE = frozenset(
        {
            "short_description",
            "description",
            "category_id",
            "destination_id",
            "duration_days",
            "price_per_person",
            "max_group_size",
            "meeting_point",
            "default_start_time",
        }
    )

    title: Title | None = None
    short_description: ShortDescription | None = None
    description: LongText | None = None
    category_id: uuid.UUID | None = None
    destination_id: uuid.UUID | None = None
    duration_days: Days | None = None
    price_per_person: Price | None = None
    max_group_size: GroupSize | None = None
    meeting_point: MeetingPoint | None = None
    included_items: Items | None = None
    excluded_items: Items | None = None
    time_zone: TimeZone | None = Field(
        default=None,
        description="Changing it moves every date that hasn't started, so it is refused with "
        "409 DATE_HAS_BOOKINGS while one of them has pending or accepted bookings. So is "
        "changing `duration_days`.",
    )
    default_start_time: LocalTime | None = None


class TourPolicyChoice(RequestModel):
    """One of `GET /cancellation-policies`."""

    policy_id: uuid.UUID


class TourPriceChoice(RequestModel):
    price_per_person: Price


def _known_feature(key: str) -> str:
    if key not in FEATURE_KEYS:
        raise ValueError("not one of the features in GET /tour-features")
    return key


FeatureKey = Annotated[
    str,
    AfterValidator(_known_feature),
    WithJsonSchema({"type": "string", "enum": [f.key for f in FEATURES]}),
]


class TourFeaturesChoice(RequestModel):
    """Only the answers to change. The others stay as they are."""

    answers: Annotated[
        dict[FeatureKey, StrictBool | None],
        Field(
            max_length=len(FEATURES),
            description="Yes, no, or null for not answered, by `key` of `GET /tour-features`.",
            examples=[{"hotel_pickup": True, "pets_allowed": False}],
        ),
    ]


class CategoryRef(ResponseModel):
    id: uuid.UUID
    name: str
    slug: str


class DestinationRef(ResponseModel):
    id: uuid.UUID
    name: str
    slug: str
    country_code: str


class TourImageOut(ResponseModel):
    id: uuid.UUID
    media_id: uuid.UUID
    url: str = Field(description="The large version. Same as `urls.large`.")
    urls: dict[str, str] = Field(
        description="Each version by name: `thumb` (320 px), `medium` (960 px) and `large` "
        "(2048 px). Photos from before the media service may only have `large` for a while."
    )
    alt_text: str | None
    sort_order: int

    @classmethod
    def build(cls, image: TourImage, photos: Photos) -> Self:
        urls = photos.urls(image)
        return cls(
            id=image.id,
            media_id=image.media_id,
            url=urls.get("large") or next(iter(urls.values()), ""),
            urls=urls,
            alt_text=image.alt_text,
            sort_order=image.sort_order,
        )


class TourImageAttach(RequestModel):
    media_id: uuid.UUID = Field(description="From POST /media/uploads, purpose `tour_photo`.")
    alt_text: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, max_length=200),
        Field(description="Describes the image for people who cannot see it."),
    ] = None


class ImageOrder(RequestModel):
    """Every image of the tour, in the wanted order. The first one is the cover."""

    image_ids: Annotated[list[uuid.UUID], Field(max_length=100)]


_FROM_PRICE = Field(
    default=None,
    description="The lowest price among the dates that can be booked, or `price_per_person` when "
    "there is none. When a date sells out or starts, it follows within the hour.",
)


def _values(model: type[ResponseModel], tour: Tour, *others: str) -> dict[str, object]:
    """What the model takes from the tour as it is, and the "from" price. Not the others."""
    names = model.model_fields.keys() - {"from_price", *others}
    return {n: getattr(tour, n) for n in names} | {"from_price": listed_price(tour)}


class TourOut(ResponseModel):
    """The provider's own view of a tour."""

    id: uuid.UUID
    title: str
    slug: str
    status: TourStatus
    rejection_reason: str | None
    short_description: str | None
    description: str | None
    category: CategoryRef | None
    destination: DestinationRef | None
    duration_days: int | None
    price_per_person: Decimal | None
    from_price: Decimal | None = _FROM_PRICE
    currency: str
    max_group_size: int | None
    meeting_point: str | None
    included_items: list[str]
    excluded_items: list[str]
    features: dict[str, bool] = Field(
        default={}, description="The answers so far. A feature that is missing isn't answered."
    )
    cancellation_terms: CancellationTermsOut | None = Field(
        default=None, description="The cancellation policy that new bookings get."
    )
    time_zone: str | None
    default_start_time: LocalTime | None
    images: list[TourImageOut]
    is_featured: bool
    average_rating: Decimal
    review_count: int
    booking_count: int
    submitted_at: datetime | None
    published_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def build(cls, tour: Tour, photos: Photos) -> Self:
        values = _values(cls, tour, "images", "features")
        images = [TourImageOut.build(i, photos) for i in tour.images]
        return cls.model_validate({**values, "images": images, "features": answers(tour)})


Capacity = Annotated[int, Field(ge=1, le=10_000)]


class TourDateCreate(RequestModel):
    """Needs the tour's time zone (409 TOUR_TIME_ZONE_MISSING). The date must start later
    than now."""

    date: dt.date = Field(description="The first day, in the tour's time zone.")
    start_time: LocalTime | None = Field(
        default=None, description="Defaults to the tour's `default_start_time`, else 09:00."
    )
    capacity: Capacity
    price_per_person: Price | None = Field(
        default=None, description="Only if this date costs something else than the tour."
    )


class TourDateUpdate(PatchModel):
    """`start_time` can't change once the date has started (409 TOUR_DATE_PASSED), or while it
    has pending or accepted bookings (409 DATE_HAS_BOOKINGS: an admin can change it then).

    `price_per_person` can change until the date starts, also with bookings: they keep their
    price. Null removes it, and the date costs what the tour costs."""

    NULLABLE = frozenset({"price_per_person"})

    capacity: Capacity | None = None
    status: TourDateStatus | None = None
    start_time: LocalTime | None = None
    price_per_person: Price | None = None


class TourDateOut(ResponseModel):
    id: uuid.UUID
    tour_id: uuid.UUID
    date: dt.date
    start_time: LocalTime
    starts_at: datetime = Field(description="The start, in UTC.")
    ends_at: datetime = Field(
        description="Local midnight after the tour's last day, in UTC. Auto-complete counts "
        "from here."
    )
    time_zone: str
    capacity: int
    reserved_capacity: int
    available_capacity: int
    status: TourDateStatus
    price_per_person: Decimal | None = Field(
        default=None, description="The date's own price. Empty: it costs what the tour costs."
    )
    effective_price: Decimal | None = Field(
        default=None, description="What a traveler pays. Empty only while the tour has no price."
    )

    @classmethod
    def build(cls, item: TourDate, tour: Tour) -> Self:
        names = cls.model_fields.keys() - {"time_zone", "effective_price"}
        return cls.model_validate(
            {n: getattr(item, n) for n in names}
            | {
                "time_zone": tour.time_zone or "UTC",
                "effective_price": effective_price(tour, item),
            }
        )


class AdminTourDateUpdate(RequestModel):
    """Move a date's start, even with bookings. Every traveler with a pending or accepted
    booking on it is told."""

    start_time: LocalTime


class AdminProviderRef(ResponseModel):
    id: uuid.UUID
    business_name: str
    approval_status: ApprovalStatus


class AdminTourOut(TourOut):
    provider: AdminProviderRef


class TourApproveRequest(RequestModel):
    """Send the `submitted_at` of the tour you reviewed. If the provider has submitted it again
    since, it is not approved, and you get 409 TOUR_CHANGED."""

    submitted_at: AwareDatetime | None = None


class TourRejectRequest(RequestModel):
    """The provider sees this reason, so write it for them."""

    reason: Annotated[str, _text(1000)]


# --- public ----------------------------------------------------------------------


class TourSort(StrEnum):
    newest = "newest"
    price_asc = "price_asc"
    price_desc = "price_desc"
    rating = "rating"
    popularity = "popularity"


_Slug = Annotated[str, StringConstraints(pattern=SLUG_PATTERN, max_length=MAX_SLUG_LENGTH)]
_PriceBound = Annotated[
    Decimal, Field(ge=0, le=99_999_999, decimal_places=2), AfterValidator(_two_places)
]
_Rating = Annotated[Decimal, Field(ge=0, le=5, decimal_places=2), AfterValidator(_two_places)]
_DaysBound = Annotated[int, Field(ge=1, le=365)]


class TourFilters(BaseModel):
    """What a visitor can narrow the tours by."""

    destination: Annotated[_Slug | None, Field(description="Destination slug.")] = None
    category: Annotated[_Slug | None, Field(description="Category slug.")] = None
    min_price: _PriceBound | None = None
    max_price: _PriceBound | None = None
    min_duration: _DaysBound | None = None
    max_duration: _DaysBound | None = None
    group_size: Annotated[
        GroupSize | None, Field(description="Only tours that take a group of so many people.")
    ] = None
    min_rating: _Rating | None = None
    month: Annotated[
        str | None,
        StringConstraints(pattern=r"^20[0-9]{2}-(0[1-9]|1[0-2])$"),
        Field(
            description="Only tours with a date in this month that can be booked, such as "
            "`2027-03`. Months follow the calendar where the tour happens. "
            "`min_price` and `max_price` then count for the dates in it.",
        ),
    ] = None


FeatureKeys = Annotated[
    list[FeatureKey],
    Field(max_length=len(FEATURES)),
    AfterValidator(lambda keys: list(dict.fromkeys(keys))),
]


class TourSearch(TourFilters):
    """Query parameters of the public tour list."""

    q: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, max_length=100),
        AfterValidator(reject_nul),
        Field(description="Matches the tour title or the destination name."),
    ] = None
    features: Annotated[
        FeatureKeys,
        Field(
            description="Only tours whose provider confirmed every one of these. "
            "The keys are in `GET /tour-features`.",
        ),
    ] = []
    featured: bool | None = None
    sort: TourSort = TourSort.newest
    limit: Annotated[int, Field(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT
    cursor: Annotated[str | None, Field(max_length=512)] = None


class TourFeatureOut(ResponseModel):
    """A feature that a provider can confirm and a visitor can filter by."""

    key: str
    label: str
    group: FeatureGroup


class ProviderRef(ResponseModel):
    id: uuid.UUID
    business_name: str


class PublicProviderOut(ProviderRef):
    """No email or phone: contact details are not public."""

    description: str | None
    location: str | None
    logo_url: str | None


class TourCardOut(ResponseModel):
    """One tour in the public list."""

    id: uuid.UUID
    title: str
    slug: str
    short_description: str
    category: CategoryRef
    destination: DestinationRef
    provider: ProviderRef
    cover_image: TourImageOut | None
    duration_days: int
    price_per_person: Decimal
    from_price: Decimal | None = _FROM_PRICE
    prices_differ: bool | None = Field(
        default=None,
        description="Whether some dates that can be booked cost something else than `from_price`.",
    )
    currency: str
    average_rating: Decimal
    review_count: int
    is_featured: bool
    published_at: datetime

    @classmethod
    def build(cls, tour: Tour, photos: Photos) -> Self:
        values = _values(cls, tour, "cover_image", "prices_differ")
        cover = TourImageOut.build(tour.images[0], photos) if tour.images else None
        return cls.model_validate({**values, "cover_image": cover})


class PublicTourOut(ResponseModel):
    """Everything a visitor sees on the tour page."""

    id: uuid.UUID
    title: str
    slug: str
    short_description: str
    description: str
    category: CategoryRef
    destination: DestinationRef
    provider: PublicProviderOut
    images: list[TourImageOut]
    duration_days: int
    price_per_person: Decimal
    from_price: Decimal | None = _FROM_PRICE
    currency: str
    max_group_size: int
    meeting_point: str
    included_items: list[str]
    excluded_items: list[str]
    features: list[str] = Field(
        default=[], description="Keys of `GET /tour-features` that the provider confirmed."
    )
    cancellation_terms: CancellationTermsOut | None = Field(
        default=None, description="The cancellation policy that a booking made now gets."
    )
    time_zone: str
    average_rating: Decimal
    review_count: int
    is_featured: bool
    published_at: datetime

    @classmethod
    def build(cls, tour: Tour, photos: Photos) -> Self:
        values = _values(cls, tour, "images", "features", "provider")
        images = [TourImageOut.build(i, photos) for i in tour.images]
        provider = PublicProviderOut(
            id=tour.provider.id,
            business_name=tour.provider.business_name,
            description=tour.provider.description,
            location=tour.provider.location,
            logo_url=photos.logo_url(tour.provider),
        )
        features = [key for key, offered in answers(tour).items() if offered]
        return cls.model_validate(
            {**values, "images": images, "features": features, "provider": provider}
        )


class PublicTourDateOut(ResponseModel):
    id: uuid.UUID
    date: dt.date
    start_time: LocalTime
    starts_at: datetime
    ends_at: datetime
    time_zone: str
    available_capacity: int
    price_per_person: Decimal | None = Field(
        default=None, description="What this date costs. Send it back when you book."
    )
