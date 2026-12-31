"""Fill a LOCAL database with sample data so the API has something to show. Safe to repeat.

    python scripts/seed.py

Every account gets the password in SEED_PASSWORD (default "Passw0rd!"), so this refuses to
run against anything but a local database. The one exception is the staging site: with
SAMPLE_DATA=on, ENVIRONMENT=staging and a SEED_PASSWORD of its own, and only if the database has
nobody in it but the people of this sample (docs/runbooks/staging.md). There it also adds new tour
dates at every start, because the first ones pass."""

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # allow `python scripts/x.py`

import asyncio
import os
import sys
import uuid
from dataclasses import dataclass
from datetime import date, time, timedelta
from decimal import Decimal
from io import BytesIO

from PIL import Image
from sqlalchemy import func, or_, select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from app import models_registry  # noqa: F401 - register every model with the mapper
from app.core.clock import utc_now, utc_today
from app.core.security import hash_password
from app.core.slugs import slugify
from app.core.storage import Storage, create_storage
from app.integrations.media import MarketplaceMediaAccess
from app.integrations.search import search_context
from app.media_config import PURPOSES
from app.modules.auth.repository import AuthRepository
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.cancellation.service import default_policy, policy_terms
from app.modules.catalog.models import Category, Destination
from app.modules.media import api as media_api
from app.modules.media.api import MediaContext
from app.modules.reviews.models import Review
from app.modules.reviews.repository import ReviewRepository
from app.modules.tours.models import Tour, TourDate, TourFeature, TourImage, TourStatus
from app.modules.tours.pricing import price_of
from app.modules.tours.service import make_slug
from app.modules.tours.times import place, start_of
from app.modules.users.models import ApprovalStatus, ProviderProfile, User, UserRole

PROVIDER = "seed-provider@example.com"
PENDING_PROVIDER = "seed-new-provider@example.com"
TRAVELER = "seed-traveler@example.com"
SECOND_TRAVELER = "seed-traveler-2@example.com"  # has a finished trip to review

CATEGORIES = ["Adventure", "Culture and History", "Water Sports", "City Tours"]
DESTINATIONS = [("Luxor", "EG"), ("Cairo", "EG"), ("Hurghada", "EG"), ("Dubai", "AE")]
DEFAULT_PASSWORD = "Passw0rd!"
PROVIDER_TEXT = "Sample provider created by the seed script."
DATE_WEEKS = (1, 2, 4, 8)
ZONES = {"EG": "Africa/Cairo", "AE": "Asia/Dubai"}


@dataclass(frozen=True)
class Sample:
    title: str
    category: str
    destination: str
    days: int
    price: str
    status: TourStatus = TourStatus.published
    featured: bool = False
    reason: str | None = None
    features: str = ""  # keys of app/tour_features.py; a minus in front means "no"


S = TourStatus
TOURS = [
    Sample("Valley of the Kings Day Tour", "Culture and History", "Luxor", 1, "65.00",
            featured=True, features="hotel_pickup air_conditioned english_guide -pets_allowed"),
    Sample("Hot Air Balloon over Luxor", "Adventure", "Luxor", 1, "110.00",
            features="hotel_pickup hotel_dropoff beginner_friendly -wheelchair_accessible"),
    Sample("Nile Cruise from Luxor", "Culture and History", "Luxor", 4, "420.00", featured=True),
    Sample("Pyramids and Sphinx Tour", "Culture and History", "Cairo", 1, "55.00"),
    Sample("Old Cairo Food Walk", "City Tours", "Cairo", 1, "35.00"),
    Sample("Giftun Island Snorkeling", "Water Sports", "Hurghada", 1, "45.00"),
    Sample("Red Sea Diving Week", "Water Sports", "Hurghada", 7, "690.00"),
    Sample("Dubai Desert Safari", "Adventure", "Dubai", 1, "75.00",
            features="hotel_pickup air_conditioned family_friendly -little_walking"),
    Sample("Dubai City Highlights", "City Tours", "Dubai", 2, "150.00",
            features="airport_pickup good_for_seniors toilets_on_the_way private_tour"),
    Sample("Luxor by Bicycle", "Adventure", "Luxor", 1, "25.00", S.draft),
    Sample("Cairo Night Photography", "City Tours", "Cairo", 1, "60.00", S.pending_review),
    Sample("Dubai Yacht Evening", "Water Sports", "Dubai", 1, "199.00", S.rejected,
            reason="Please add what is included in the price."),
]  # fmt: skip

# (status, travelers, days from today)
BOOKINGS = [
    (BookingStatus.pending, 2, 20),
    (BookingStatus.accepted, 3, 25),
    (BookingStatus.completed, 1, -10),
]


def refuse_reason(
    environment: str,
    database_url: str,
    sample_data: bool = False,
    password: str = DEFAULT_PASSWORD,
) -> str | None:
    """Why seeding must not run here, or None. The accounts have a well-known password."""
    if sample_data and environment == "staging":
        if password == DEFAULT_PASSWORD or len(password) < 12:
            return "SEED_PASSWORD must be your own, with 12 characters or more."
        return None
    if environment not in ("local", "test"):
        return f"ENVIRONMENT is {environment}; sample data is for local development only."
    if make_url(database_url).host not in ("localhost", "127.0.0.1", "::1", "db"):
        return "DATABASE_URL does not point at a local database."
    return None


async def somebody_elses(session: AsyncSession) -> bool:
    """Whether people use this database who don't come from this sample: then it's a real one.
    An admin alone doesn't count: a new environment starts with one."""
    people = select(User.id).where(User.role != UserRole.admin).limit(1)
    if (await session.execute(people)).first() is None:
        return False
    # Its name alone isn't enough: anybody could register that address.
    ours = (
        select(User.id)
        .join(ProviderProfile, ProviderProfile.user_id == User.id)
        .where(User.email == PROVIDER, ProviderProfile.description == PROVIDER_TEXT)
    )
    return (await session.execute(ours)).first() is None


async def top_up_dates(session: AsyncSession) -> int:
    """New dates for the sample tours, so that there is always something to book."""
    tours = await session.scalars(
        select(Tour)
        .join(ProviderProfile, ProviderProfile.id == Tour.provider_id)
        .join(User, User.id == ProviderProfile.user_id)
        .where(User.email == PROVIDER, Tour.status == TourStatus.published)
    )
    added = 0
    for tour in tours.all():
        dates = await session.execute(
            select(TourDate.date, TourDate.capacity - TourDate.reserved_capacity).where(
                TourDate.tour_id == tour.id, TourDate.date > utc_today() + timedelta(days=1)
            )
        )
        places = {day: free for day, free in dates.all()}
        for day in _days():
            # A date some days away covers it too, or a start every day would add one every day.
            if any(free > 0 and abs((day - other).days) <= 3 for other, free in places.items()):
                continue
            while day in places:  # sold out
                day += timedelta(days=1)
            add_date(session, tour, day)
            places[day] = 12
            added += 1
    await session.commit()
    return added


def _days() -> list[date]:
    return [utc_today() + timedelta(weeks=weeks) for weeks in DATE_WEEKS]


def add_date(session: AsyncSession, tour: Tour, day: date) -> None:
    tour_date = TourDate(tour_id=tour.id, date=day, start_time=start_of(tour), capacity=12)
    place(tour_date, tour)
    session.add(tour_date)


def _picture(index: int) -> bytes:
    """A plain two-color gradient, different for every tour."""
    hue = index * 37 % 256
    gradient = Image.linear_gradient("L").resize((1200, 800))
    flat = Image.new("L", gradient.size)
    image = Image.merge("HSV", (flat.point(lambda _: hue), flat.point(lambda _: 150), gradient))
    buffer = BytesIO()
    image.convert("RGB").save(buffer, "JPEG")
    return buffer.getvalue()


async def add_account(
    session: AsyncSession,
    email: str,
    name: str,
    role: UserRole,
    password_hash: str,
    business: tuple[str, ApprovalStatus] | None = None,
) -> tuple[User, bool]:
    existing = await AuthRepository(session).get_user_by_email(email)
    if existing is not None:
        return existing, False
    user = User(email=email, name=name, role=role, password_hash=password_hash)
    session.add(user)
    await session.flush()
    if business:
        business_name, approval = business
        session.add(
            ProviderProfile(
                user_id=user.id,
                business_name=business_name,
                description=PROVIDER_TEXT,
                location="Luxor, Egypt",
                contact_email=email,
                approval_status=approval,
            )
        )
        await session.flush()
    await session.refresh(user, ["provider_profile"])
    return user, True


async def seed(session: AsyncSession, storage: Storage, password: str) -> dict[str, int]:
    """Add whatever sample data is missing and return how much was added."""
    added = {
        "categories": 0,
        "destinations": 0,
        "accounts": 0,
        "tours": 0,
        "bookings": 0,
        "reviews": 0,
    }

    categories: dict[str, Category] = {}
    for name in CATEGORIES:
        match = or_(func.lower(Category.name) == name.lower(), Category.slug == slugify(name))
        category = (await session.execute(select(Category).where(match))).scalars().first()
        if category is None:
            category = Category(name=name, slug=slugify(name))
            session.add(category)
            added["categories"] += 1
        categories[name] = category

    destinations: dict[str, Destination] = {}
    for name, country in DESTINATIONS:
        found = select(Destination).where(Destination.slug == slugify(name))
        destination = (await session.execute(found)).scalars().first()
        if destination is None:
            destination = Destination(name=name, slug=slugify(name), country_code=country)
            session.add(destination)
            added["destinations"] += 1
        destinations[name] = destination
    await session.flush()

    password_hash = hash_password(password)
    provider, created = await add_account(
        session, PROVIDER, "Seed Provider", UserRole.provider, password_hash,
        ("Nile Adventures", ApprovalStatus.approved),
    )  # fmt: skip
    added["accounts"] += created
    _, created = await add_account(
        session, PENDING_PROVIDER, "Seed New Provider", UserRole.provider, password_hash,
        ("Waiting For Approval Tours", ApprovalStatus.pending),
    )  # fmt: skip
    added["accounts"] += created
    traveler, created = await add_account(
        session, TRAVELER, "Seed Traveler", UserRole.traveler, password_hash
    )
    added["accounts"] += created
    second, created = await add_account(
        session, SECOND_TRAVELER, "Second Traveler", UserRole.traveler, password_hash
    )
    added["accounts"] += created

    assert provider.provider_profile is not None
    provider_id = provider.provider_profile.id
    has_tours = select(Tour.id).where(Tour.provider_id == provider_id).limit(1)
    if (await session.execute(has_tours)).first() is None:
        for index, sample in enumerate(TOURS):
            await add_tour(session, storage, provider_id, index, sample, categories, destinations)
            added["tours"] += 1
        await session.flush()
    for person in (traveler, second):
        has_bookings = select(Booking.id).where(Booking.traveler_id == person.id).limit(1)
        if (await session.execute(has_bookings)).first() is None:
            added["bookings"] += await _add_bookings(session, provider_id, person)
    added["reviews"] = await _add_review(session, traveler)
    await session.commit()
    return added


async def _add_bookings(session: AsyncSession, provider_id: uuid.UUID, traveler: User) -> int:
    """One pending, one accepted and one completed booking, each on its own tour."""
    stmt = (
        select(Tour)
        .where(Tour.provider_id == provider_id, Tour.status == TourStatus.published)
        .order_by(Tour.id)
        .limit(len(BOOKINGS))
        .with_for_update(key_share=True)  # the API may be changing the same counters
        .execution_options(populate_existing=True)
    )
    tours = list((await session.execute(stmt)).scalars())
    for tour, (status, travelers, days) in zip(tours, BOOKINGS, strict=False):
        assert tour.cancellation_policy_id is not None
        day = utc_today() + timedelta(days=days)
        stmt_date = select(TourDate).where(TourDate.tour_id == tour.id, TourDate.date == day)
        date = (await session.execute(stmt_date.with_for_update())).scalar_one_or_none()
        if date is None:
            date = TourDate(
                tour_id=tour.id,
                date=day,
                start_time=start_of(tour),
                capacity=12,
                reserved_capacity=0,
            )
            place(date, tour)
            session.add(date)
            await session.flush()
        price = price_of(tour, date)
        date.capacity = max(date.capacity, date.reserved_capacity + travelers)
        date.reserved_capacity += travelers
        if status is not BookingStatus.pending:
            tour.booking_count += 1
        session.add(
            Booking(
                tour_id=tour.id,
                tour_date_id=date.id,
                traveler_id=traveler.id,
                number_of_travelers=travelers,
                unit_price=price,
                total_price=price * travelers,
                status=status,
                contact_name=traveler.name,
                contact_email=traveler.email,
                traveler_note="Sample booking created by the seed script.",
                cancellation_terms=(
                    await policy_terms(session, tour.cancellation_policy_id)
                ).model_dump(mode="json"),
                **(
                    {"completed_at": date.ends_at, "completed_by": "provider"}
                    if status is BookingStatus.completed
                    else {}
                ),
            )
        )
    await session.flush()
    return len(tours)


async def _add_review(session: AsyncSession, traveler: User) -> int:
    """One review of the completed sample booking, unless the traveler has written one."""
    written = select(Review.id).where(Review.traveler_id == traveler.id).exists()
    stmt = (
        select(Booking)
        .where(
            Booking.traveler_id == traveler.id,
            Booking.status == BookingStatus.completed,
            ~written,
        )
        .limit(1)
    )
    booking = (await session.execute(stmt)).scalar_one_or_none()
    if booking is None:
        return 0
    repo = ReviewRepository(session)
    tour = await repo.lock_tour(booking.tour_id)
    session.add(
        Review(
            booking_id=booking.id,
            tour_id=tour.id,
            traveler_id=traveler.id,
            confirmed=True,
            rating=5,
            comment="Sample review created by the seed script.",
        )
    )
    await repo.recompute_rating(tour)
    return 1


async def add_tour(
    session: AsyncSession,
    storage: Storage,
    provider_id: uuid.UUID,
    index: int,
    sample: Sample,
    categories: dict[str, Category],
    destinations: dict[str, Destination],
) -> None:
    live = sample.status is TourStatus.published
    tour = Tour(
        provider_id=provider_id,
        category_id=categories[sample.category].id,
        destination_id=destinations[sample.destination].id,
        title=sample.title,
        slug=make_slug(sample.title),
        short_description=f"{sample.title} with a local guide.",
        description=f"Sample description for {sample.title}. Small groups and a relaxed pace.",
        duration_days=sample.days,
        price_per_person=Decimal(sample.price),
        max_group_size=12,
        meeting_point=f"{sample.destination} main square",
        time_zone=ZONES[destinations[sample.destination].country_code],
        default_start_time=time(9),
        included_items=["Local guide", "Hotel pickup"],
        excluded_items=["Flights", "Tips"],
        cancellation_policy_id=(await default_policy(session)).id,
        status=sample.status,
        rejection_reason=sample.reason,
        is_featured=sample.featured,
        published_at=utc_now() - timedelta(days=index) if live else None,
    )
    session.add(tour)
    await session.flush()
    session.add_all(
        TourFeature(tour_id=tour.id, feature=f.removeprefix("-"), offered=not f.startswith("-"))
        for f in sample.features.split()
    )
    # The photo goes in like an upload through the media service: in three sizes.
    media = MediaContext(
        purposes=PURPOSES, public=storage, private=storage, access=MarketplaceMediaAccess()
    )
    profile = await session.get(ProviderProfile, provider_id)
    assert profile is not None
    item, _ = await media_api.ingest(
        session, media, profile.user_id, "tour_photo", _picture(index), None
    )
    await media_api.attach(
        session,
        media,
        item.id,
        owner_id=profile.user_id,
        purpose="tour_photo",
        target=("tour", tour.id),
    )
    session.add(TourImage(tour_id=tour.id, media_id=item.id, alt_text=sample.title, sort_order=0))
    for day in _days():
        add_date(session, tour, day)


async def _run() -> int:
    from app.core.config import get_settings
    from app.core.db import create_engine_from_settings, create_sessionmaker

    settings = get_settings()
    password = os.environ.get("SEED_PASSWORD") or DEFAULT_PASSWORD
    hosted = os.environ.get("SAMPLE_DATA") == "on"
    reason = refuse_reason(settings.environment, settings.database_url, hosted, password)
    if reason:
        print(reason, file=sys.stderr)
        return 2
    storage = create_storage(settings)
    engine = create_engine_from_settings(settings)
    sessions = create_sessionmaker(engine)
    try:
        async with sessions() as session:
            if hosted and await somebody_elses(session):
                print("This database has people who are not from the sample.", file=sys.stderr)
                return 2
            added = await seed(session, storage, password)
            if hosted:
                added["new dates"] = await top_up_dates(session)
        if hosted:
            # Staging has no scheduled jobs, which would do this.
            await search_context(settings, None, sessions, lambda: None).index.compare(sessions)
    finally:
        await engine.dispose()
    print("Added: " + ", ".join(f"{count} {what}" for what, count in added.items()))
    if hosted:
        return 0  # the host keeps what is printed here
    if added["accounts"]:
        print(f"New accounts use the password: {password}")
    print(f"  approved provider: {PROVIDER}")
    print(f"  pending provider:  {PENDING_PROVIDER}")
    print(f"  traveler:          {TRAVELER}")
    print(f"  second traveler:   {SECOND_TRAVELER} (has a finished trip to review)")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_run()))
