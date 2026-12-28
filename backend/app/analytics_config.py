"""What the marketplace counts (N§6.1, N§8, N§9): its events, buckets, daily totals and reports.

`docs/analytics/catalog.json` is written from this (scripts/export_events.py). The website's
events are sent by frontend/src/analytics, whose tests compare theirs with the catalog."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from app.contracts.analytics import (
    AnalyticsConfig,
    Buckets,
    CrossCheck,
    DemandSpec,
    EventProps,
    EventSpec,
    Figure,
    FunnelStep,
    Price,
    ReportSpec,
    RollupSpec,
)
from app.core.slugs import MAX_SLUG_LENGTH, SLUG_PATTERN
from app.modules.tours.schemas import TourSort

Group = Annotated[int, Field(ge=1, le=500)]
Slug = Annotated[str, Field(pattern=SLUG_PATTERN, max_length=MAX_SLUG_LENGTH)]

Page = Literal[
    "home",
    "tours",
    "tour",
    "book",
    "login",
    "register",
    "forgot_password",
    "reset_password",
    "account",
    "bookings",
    "notifications",
    "privacy",
    "other",
]


class TourFacts(EventProps):
    """What the server knows about a tour, and about the date an event names."""

    price: Price | None = None  # per person
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    days_ahead: int | None = None  # whole days until the date starts
    places_left: int | None = None


# --- the website's events ------------------------------------------------------------


class PageOpened(EventProps):
    page: Page  # never the address


class ToursSearched(EventProps):
    destination: Slug | None = None
    category: Slug | None = None
    sort: TourSort | None = None
    has_words: bool = False  # whether words were typed, never which
    by_sentence: bool = False  # the search that understands sentences, not the plain list
    min_price: Price | None = None
    max_price: Price | None = None
    results: Literal["0", "1-5", "6+"]


class PriceShown(EventProps):
    price: Price  # what the page showed, per person


class DateChosen(PriceShown):
    item_id: UUID  # the tour date
    group: Group


class BookingRefused(EventProps):
    item_id: UUID
    group: Group
    reason: Literal["sold_out", "group_too_large", "date_closed", "too_many_requests", "other"]


# --- the server's events -------------------------------------------------------------


class BookingFacts(EventProps):
    """A booking when something happened to it. Not which booking, nor whose."""

    group: Annotated[int, Field(ge=1)]
    price: Price  # per person, as booked
    value: Price  # the whole booking
    days_ahead: int | None = None  # below 0 once the tour has started
    places_left: int | None = None  # just before the request


class CancellationFacts(BookingFacts):
    """None when it isn't known, which is not the same as free."""

    cancelled_by: Literal["traveler", "provider", "admin", "system"] | None = None
    penalty_percent: Annotated[int, Field(ge=0, le=100)] | None = None


BOOKING_EVENT_NAMES = (
    "booking_requested",
    "booking_awaiting_payment",
    "booking_accepted",
    "booking_rejected",
    "booking_expired",
    "booking_cancelled",
    "booking_completed",
    "booking_no_show",
)

EVENTS = (
    EventSpec("page_opened", "web", PageOpened),
    EventSpec("tours_searched", "web", ToursSearched, known=("destination", "category")),
    EventSpec("tour_viewed", "web", PriceShown, subject=True, shown=("price",)),
    EventSpec("sign_in_asked", "web", subject=True),
    EventSpec("booking_form_opened", "web", PriceShown, subject=True, shown=("price",)),
    *(
        EventSpec(name, "web", DateChosen, subject=True, item="item_id", shown=("price",))
        for name in ("quote_seen", "booking_sent")
    ),
    EventSpec("booking_refused", "web", BookingRefused, subject=True, item="item_id"),
    *(
        EventSpec(
            name,
            "server",
            CancellationFacts if name == "booking_cancelled" else BookingFacts,
            subject=True,
        )
        for name in BOOKING_EVENT_NAMES
    ),
)

_TOUR_EVENTS = tuple(spec.name for spec in EVENTS if spec.subject)

_TOUR_FIGURES = (
    Figure("views", "tour_viewed"),
    Figure("requests", "booking_requested"),
    Figure("accepted", "booking_accepted"),
)

ANALYTICS = AnalyticsConfig(
    events=EVENTS,
    facts=TourFacts,
    buckets={
        "lead": Buckets("days_ahead", (0, 2, 4, 8, 15, 31, 61, 91)),
        "seats": Buckets("places_left", (0, 1, 4, 10)),
        "group": Buckets("group", (1, 2, 3, 5, 9)),
    },
    cross_checks=(CrossCheck(web="booking_sent", server="booking_requested"),),
    reports=ReportSpec(
        site="site",
        owner="owner",
        subject="subject",
        site_figures=(Figure("visits", "page_opened", "visits"), *_TOUR_FIGURES),
        owner_figures=(Figure("visits", "tour_viewed", "visits"), *_TOUR_FIGURES),
        funnel=(
            FunnelStep("tour_viewed"),
            FunnelStep("sign_in_asked", optional=True),  # only those not signed in yet
            FunnelStep("booking_form_opened"),
            FunnelStep("quote_seen"),
            FunnelStep("booking_sent"),
        ),
        value="bookings",
        value_event="booking_requested",
        traffic="traffic",
        demand=DemandSpec("demand", by=("destination", "category"), empty=("results", "0")),
        refusals="refusals",
    ),
    rollups=(
        RollupSpec("site", events=tuple(spec.name for spec in EVENTS), detailed=False),
        RollupSpec(
            "traffic",
            events=("page_opened", "tour_viewed", "booking_sent"),
            dims=("channel", "country", "device"),
            separate=True,
        ),
        RollupSpec("owner", events=_TOUR_EVENTS, by="owner", detailed=False),
        RollupSpec("subject", events=_TOUR_EVENTS, by="subject"),
        # The value of bookings has a total of its own: it adds up to any level, visits don't.
        RollupSpec(
            "bookings",
            events=BOOKING_EVENT_NAMES,
            by="subject",
            dims=("currency",),
            value="value",
        ),
        RollupSpec(
            "demand", events=("tours_searched",), dims=("destination", "category", "results")
        ),
        RollupSpec("refusals", events=("booking_refused",), by="subject", dims=("reason",)),
        RollupSpec(
            "offers",
            events=(
                "tour_viewed",
                "quote_seen",
                "booking_sent",
                "booking_refused",
                "booking_requested",
                "booking_accepted",
            ),
            by="subject",
            dims=("price", "currency", "lead", "seats", "group"),
            current=("price",),
        ),
    ),
)
