from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.clock import utc_now, utc_today
from app.core.security import hash_password
from app.modules.auth.models import UserIdentity
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.bookings.states import OPEN_STATUSES, counts_as_booking, holds_places
from app.modules.cancellation.service import default_policy, policy_terms
from app.modules.catalog.models import Category, Destination
from app.modules.media.models import Media
from app.modules.payments.models import Payout
from app.modules.pricing.models import PriceSuggestion
from app.modules.reviews.models import Review, ReviewStatus
from app.modules.tours.models import Tour, TourDate, TourDateStatus, TourImage, TourStatus
from app.modules.tours.pricing import price_of
from app.modules.tours.times import place
from app.modules.users.models import ApprovalStatus, ProviderProfile, User, UserRole, UserStatus

DEFAULT_PASSWORD = "Passw0rd!"
_HASH_CACHE: dict[str, str] = {}


def _hash(raw: str) -> str:
    if raw not in _HASH_CACHE:
        _HASH_CACHE[raw] = hash_password(raw)
    return _HASH_CACHE[raw]


async def make_user(
    session: AsyncSession,
    *,
    role: UserRole = UserRole.traveler,
    status: UserStatus = UserStatus.active,
    email: str | None = None,
    password: str = DEFAULT_PASSWORD,
    name: str = "Test User",
    google: bool = False,
) -> User:
    user = User(
        name=name,
        email=email or f"user-{uuid7().hex[-12:]}@example.com",
        password_hash=_hash(password),
        role=role,
        status=status,
    )
    session.add(user)
    await session.flush()
    await session.refresh(user)
    if google:
        session.add(
            UserIdentity(
                user_id=user.id, provider="google", subject=str(user.id), email_at_link=user.email
            )
        )
        await session.flush()
    return user


async def make_provider(
    session: AsyncSession,
    *,
    approval_status: ApprovalStatus = ApprovalStatus.approved,
    email: str | None = None,
    business_name: str = "Test Tours Co",
) -> User:
    user = await make_user(session, role=UserRole.provider, email=email)
    session.add(
        ProviderProfile(
            user_id=user.id, business_name=business_name, approval_status=approval_status
        )
    )
    await session.flush()
    await session.refresh(user, ["provider_profile"])
    return user


async def make_catalog(session: AsyncSession) -> tuple[Category, Destination]:
    tag = uuid7().hex[-8:]
    category = Category(name=f"Adventure {tag}", slug=f"adventure-{tag}")
    destination = Destination(name=f"Luxor {tag}", slug=f"luxor-{tag}", country_code="EG")
    session.add_all([category, destination])
    await session.flush()
    return category, destination


async def make_tour(
    session: AsyncSession,
    provider: User,
    *,
    status: TourStatus = TourStatus.draft,
    category: Category | None = None,
    destination: Destination | None = None,
    with_image: bool = True,
    **fields: Any,
) -> Tour:
    """A complete tour in any state, bypassing the workflow."""
    assert provider.provider_profile is not None
    if category is None or destination is None:
        default_category, default_destination = await make_catalog(session)
        category = category or default_category
        destination = destination or default_destination
    values: dict[str, Any] = {
        "title": "Luxor Day Tour",
        "slug": f"luxor-day-tour-{uuid7().hex[-10:]}",
        "short_description": "Temples and tombs in one day.",
        "description": "A full day on both banks of the Nile.",
        "duration_days": 1,
        "price_per_person": Decimal("50.00"),
        "max_group_size": 10,
        "meeting_point": "Luxor Temple gate",
        "time_zone": "UTC",
        "published_at": datetime.now(UTC) if status is TourStatus.published else None,
    }
    if "cancellation_policy_id" not in fields:
        values["cancellation_policy_id"] = (await default_policy(session)).id
    values.update(fields)
    values.setdefault("from_price", values["price_per_person"])
    tour = Tour(
        provider_id=provider.provider_profile.id,
        category_id=category.id,
        destination_id=destination.id,
        status=status,
        **values,
    )
    session.add(tour)
    await session.flush()
    if with_image:
        await make_tour_image(session, tour, provider)
    return tour


async def make_media(
    session: AsyncSession,
    owner: User,
    *,
    purpose: str = "tour_photo",
    status: str = "ready",
    key: str | None = None,
    **fields: Any,
) -> Media:
    """A media item whose files need not exist."""
    media_id = uuid7()
    key = key or f"m/{media_id}/large-00000000.webp"
    values: dict[str, Any] = {
        "visibility": "private" if purpose == "document" else "public",
        "declared_type": "image/jpeg",
        "declared_size": 1000,
        "content_type": "image/webp" if status == "ready" else None,
        "variants": {"large": {"key": key, "w": 64, "h": 48, "bytes": 1000}}
        if status == "ready"
        else {},
        "raw_key": f"raw/{media_id}" if status in ("pending", "uploaded", "processing") else None,
    }
    values.update(fields)
    item = Media(id=media_id, owner_id=owner.id, purpose=purpose, status=status, **values)
    session.add(item)
    await session.flush()
    return item


async def make_tour_image(
    session: AsyncSession,
    tour: Tour,
    provider: User,
    *,
    sort_order: int = 0,
    key: str | None = None,
) -> TourImage:
    """A photo of a tour, attached like the media service attaches one."""
    key = key or f"tours/{tour.id}/{uuid7().hex[-8:]}.webp"
    media = await make_media(session, provider, key=key, attached_type="tour", attached_id=tour.id)
    image = TourImage(tour_id=tour.id, media_id=media.id, sort_order=sort_order)
    session.add(image)
    await session.flush()
    return image


async def make_tour_date(
    session: AsyncSession,
    tour: Tour,
    *,
    days_from_now: int = 7,
    capacity: int = 10,
    reserved: int = 0,
    status: TourDateStatus = TourDateStatus.open,
    start_time: time = time(0),
    **fields: Any,
) -> TourDate:
    """A date of the tour. Tours made here are in UTC and their dates start at 00:00, so a
    date's start is the start of its UTC day (as before tours had a time zone)."""
    item = TourDate(
        tour_id=tour.id,
        date=utc_today() + timedelta(days=days_from_now),
        start_time=start_time,
        capacity=capacity,
        reserved_capacity=reserved,
        status=status,
        **fields,
    )
    place(item, tour)
    session.add(item)
    await session.flush()
    return item


async def make_booking(
    session: AsyncSession,
    traveler: User,
    tour: Tour,
    date: TourDate,
    *,
    status: BookingStatus = BookingStatus.pending,
    travelers: int = 2,
    **fields: Any,
) -> Booking:
    """A booking in any state, with the date's places and the tour's counter kept right."""
    price = price_of(tour, date)
    values: dict[str, Any] = {
        "contact_name": "Mona Adel",
        "contact_email": "mona@example.com",
        "contact_phone": "+201000000",
        "cancelled_at": datetime.now(UTC) if status is BookingStatus.cancelled else None,
        "cancelled_by": "traveler" if status is BookingStatus.cancelled else None,
        "expired_reason": "no_answer" if status is BookingStatus.expired else None,
    }
    if status in (BookingStatus.completed, BookingStatus.no_show):
        values["completed_at"] = datetime.now(UTC)
        values["completed_by"] = "provider"
    if status is BookingStatus.awaiting_payment:
        values |= {
            "payment_required": True,
            "commission_percent": 10,
            "payment_due_at": datetime.now(UTC) + timedelta(hours=24),
        }
    if status in OPEN_STATUSES:
        assert tour.cancellation_policy_id is not None
        terms = await policy_terms(session, tour.cancellation_policy_id)
        values["cancellation_terms"] = terms.model_dump(mode="json")
    values.update(fields)
    booking = Booking(
        tour_id=tour.id,
        tour_date_id=date.id,
        traveler_id=traveler.id,
        number_of_travelers=travelers,
        unit_price=price,
        total_price=price * travelers,
        status=status,
        **values,
    )
    session.add(booking)
    if holds_places(status):
        date.reserved_capacity += travelers
    if counts_as_booking(status):
        tour.booking_count += 1
    await session.flush()
    return booking


async def make_review(
    session: AsyncSession,
    booking: Booking,
    *,
    rating: int = 5,
    comment: str | None = "Great day",
    status: ReviewStatus = ReviewStatus.visible,
) -> Review:
    """A review as it is stored. It does not touch the tour's rating."""
    review = Review(
        booking_id=booking.id,
        tour_id=booking.tour_id,
        traveler_id=booking.traveler_id,
        rating=rating,
        comment=comment,
        status=status,
    )
    session.add(review)
    await session.flush()
    return review


async def make_suggestion(session: AsyncSession, date: TourDate, provider: User) -> PriceSuggestion:
    """An open price suggestion, for tests about who may do what."""
    assert provider.provider_profile is not None
    now = utc_now()
    suggestion = PriceSuggestion(
        tour_id=date.tour_id,
        tour_date_id=date.id,
        provider_id=provider.provider_profile.id,
        current_price=Decimal(50),
        suggested_price=Decimal(55),
        currency="USD",
        reasons=[],
        evidence="limited",
        facts={},
        engine_version="0",
        policy_version="0",
        created_at=now,
        expires_at=now + timedelta(hours=48),
    )
    session.add(suggestion)
    await session.flush()
    return suggestion


async def make_payout(session: AsyncSession, provider: User, **fields: Any) -> Payout:
    """A receipt without bookings, for tests about who may do what."""
    assert provider.provider_profile is not None
    values = {
        "status": "issued",
        "number": f"TEST-PO-{uuid7().hex[-12:]}",
        "issued_at": utc_now(),
        "transfer_date": utc_today(),
        "bank_reference": "TT-1",
    } | fields
    payout = Payout(
        payee_id=provider.provider_profile.id,
        mode="test",
        currency="EGP",
        total_minor=450_000,
        payer_name="Tour Packages",
        payee_name=provider.provider_profile.business_name,
        prepared_by=uuid7(),
        **values,
    )
    session.add(payout)
    await session.flush()
    return payout
