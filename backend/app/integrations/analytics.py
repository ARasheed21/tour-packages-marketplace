"""The marketplace side of the analytics service: a subject is a tour, its owner the provider's
profile, an item one of its dates. And what the booking events mean to it."""

from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import Request
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analytics_config import ANALYTICS, BookingFacts, CancellationFacts, TourFacts
from app.contracts.analytics import (
    EventProps,
    HistoryItem,
    Price,
    ServerEvent,
    Subject,
    SubjectRef,
    VisitContext,
)
from app.contracts.events import (
    BookingCancelledData,
    BookingCreatedData,
    BookingSummary,
    Envelope,
    parse_data,
)
from app.core.clock import utc_now
from app.core.config import Settings
from app.core.deps import AdminUser, ProviderUser
from app.modules.analytics.context import AnalyticsContext
from app.modules.analytics.ports import AnalyticsMetrics
from app.modules.cancellation.models import CancellationPolicy
from app.modules.cancellation.terms import free_hours
from app.modules.catalog.models import Category, Destination
from app.modules.tours.browse import visible
from app.modules.tours.models import Tour, TourDate, TourDateStatus
from app.modules.tours.pricing import DATE_PRICE, LISTED_PRICE
from app.modules.tours.service import provider_id_of

COUNTRY_HEADER = "X-Edge-Country"


def analytics_context(settings: Settings, metrics: AnalyticsMetrics | None) -> AnalyticsContext:
    own = urlsplit(settings.site_url).hostname
    return AnalyticsContext(
        config=ANALYTICS,
        subjects=TourSubjects(),
        request_context=visit_context,
        history=(OfferSource(),),
        enabled=settings.analytics == "on",
        raw_days=settings.analytics_raw_days,
        detail_months=settings.analytics_detail_months,
        max_rows=settings.analytics_max_rows,
        own_hosts=frozenset({own} if own else ()),
        metrics=metrics,
    )


def visit_context(request: Request) -> VisitContext:
    """The address as the gateway found it. The country only from the edge: anyone else could
    make it up."""
    edge = bool(getattr(request.state, "edge", False))
    country = request.headers.get(COUNTRY_HEADER, "").upper() if edge else ""
    known = len(country) == 2 and country.isascii() and country.isalpha() and country != "XX"
    return VisitContext(
        address=request.client.host if request.client else "",
        user_agent=request.headers.get("User-Agent", ""),
        country=country if known else None,
    )


def days_ahead(starts_at: datetime, at: datetime) -> int:
    """Whole days until the start, rounded down: 0 is within 24 hours, below 0 is after it."""
    return (starts_at - at).days


class TourSubjects:
    async def resolve(
        self, session: AsyncSession, refs: Sequence[SubjectRef], *, public_only: bool
    ) -> dict[SubjectRef, Subject]:
        stmt = select(Tour.id, Tour.provider_id, LISTED_PRICE.label("price"), Tour.currency).where(
            Tour.id.in_({ref.subject_id for ref in refs})
        )
        tours = {
            row.id: row for row in await session.execute(visible(stmt) if public_only else stmt)
        }
        dates = {}
        if items := {ref.item_id for ref in refs if ref.item_id is not None}:
            date_stmt = (
                select(
                    TourDate.id,
                    TourDate.tour_id,
                    TourDate.starts_at,
                    DATE_PRICE.label("price"),
                    (TourDate.capacity - TourDate.reserved_capacity).label("left"),
                )
                .join(Tour, Tour.id == TourDate.tour_id)
                .where(TourDate.id.in_(items))
            )
            dates = {row.id: row for row in await session.execute(date_stmt)}
        now = utc_now()
        found = {}
        for ref in refs:
            tour = tours.get(ref.subject_id)
            date = dates.get(ref.item_id) if ref.item_id is not None else None
            if tour is None or (
                ref.item_id is not None and (date is None or date.tour_id != tour.id)
            ):
                continue
            facts = TourFacts(
                price=date.price if date else tour.price,  # what the page showed
                currency=tour.currency,
                days_ahead=days_ahead(date.starts_at, now) if date else None,
                places_left=date.left if date else None,
            )
            found[ref] = Subject(id=tour.id, owner_id=tour.provider_id, facts=facts)
        return found

    async def labels(self, session: AsyncSession, ids: Collection[UUID]) -> dict[UUID, str]:
        rows = await session.execute(select(Tour.id, Tour.title).where(Tour.id.in_(ids)))
        return {row.id: row.title for row in rows}

    async def known(self, session: AsyncSession, prop: str, values: Collection[str]) -> set[str]:
        slug = {"destination": Destination.slug, "category": Category.slug}[prop]
        return set(await session.scalars(select(slug).where(slug.in_(values))))


# --- whose reports ---------------------------------------------------------------------


async def own_business(user: ProviderUser) -> UUID:
    return provider_id_of(user)


async def whole_site(_: AdminUser) -> None:
    return None


class OfferValues(EventProps):
    price: Price | None
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    capacity: int
    reserved: int
    starts_at: datetime
    status: Literal["open"]
    # Rows from before policies could be chosen don't have these two: not known.
    policy_id: UUID
    free_hours: int | None  # cancelling is free until then; None: never


class OfferSource:
    """Every open date that hasn't started, of the tours anyone can see. A date that is closed,
    or whose tour goes offline, is no longer on offer: its history row ends."""

    kind = "tour_date"

    async def current(
        self, session: AsyncSession, *, after: UUID | None, limit: int
    ) -> Sequence[HistoryItem]:
        stmt = (
            visible(
                select(
                    TourDate.id,
                    TourDate.tour_id,
                    Tour.provider_id,
                    DATE_PRICE.label("price"),
                    Tour.currency,
                    Tour.cancellation_policy_id,
                    TourDate.capacity,
                    TourDate.reserved_capacity,
                    TourDate.starts_at,
                ).join(Tour, Tour.id == TourDate.tour_id)
            )
            .where(TourDate.status == TourDateStatus.open, TourDate.starts_at > utc_now())
            .order_by(TourDate.id)
            .limit(limit)
        )
        if after is not None:
            stmt = stmt.where(TourDate.id > after)
        rows = (await session.execute(stmt)).all()
        used = {row.cancellation_policy_id for row in rows}
        policies = select(CancellationPolicy).where(CancellationPolicy.id.in_(used))
        free = {p.id: free_hours(p.terms) for p in await session.scalars(policies)}
        return [
            HistoryItem(
                item_id=row.id,
                subject_id=row.tour_id,
                owner_id=row.provider_id,
                values=OfferValues(
                    price=row.price,
                    currency=row.currency,
                    capacity=row.capacity,
                    reserved=row.reserved_capacity,
                    starts_at=row.starts_at,
                    status="open",
                    policy_id=row.cancellation_policy_id,
                    free_hours=free[row.cancellation_policy_id],
                ),
            )
            for row in rows
        ]


# --- booking events ----------------------------------------------------------------------

BOOKING_EVENTS = {
    "BookingCreated": "booking_requested",
    "BookingAwaitingPayment": "booking_awaiting_payment",
    "BookingAccepted": "booking_accepted",
    "BookingRejected": "booking_rejected",
    "BookingExpired": "booking_expired",
    "BookingCancelled": "booking_cancelled",
    "BookingCompleted": "booking_completed",
    "BookingNoShow": "booking_no_show",
}


async def booking_event(session: AsyncSession, envelope: Envelope) -> ServerEvent | None:
    """Only the tour and the numbers. Never the booking's id, the people, or a note."""
    name = BOOKING_EVENTS.get(envelope.type)
    if name is None:
        return None
    data = parse_data(envelope)
    summary = getattr(data, "booking", None)
    assert isinstance(summary, BookingSummary)  # every booking event has one
    starts_at = summary.starts_at  # none in events queued before tours had times
    props = BookingFacts(
        group=summary.travelers,
        price=summary.total_price / summary.travelers,
        value=summary.total_price,
        days_ahead=days_ahead(starts_at, envelope.occurred_at) if starts_at else None,
        places_left=data.seats_before if isinstance(data, BookingCreatedData) else None,
    )
    if isinstance(data, BookingCancelledData):
        props = CancellationFacts(
            **dict(props), cancelled_by=data.cancelled_by, penalty_percent=data.penalty_percent
        )
    return ServerEvent(
        name=name, occurred_at=envelope.occurred_at, subject_id=summary.tour_id, props=props
    )
