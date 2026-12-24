"""Reviews that arrive at the same moment, each on its own database connection."""

import asyncio
import uuid
from collections import Counter
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.modules.bookings.models import BookingStatus
from app.modules.reviews.schemas import ReviewCreate
from app.modules.reviews.service import ReviewService
from app.modules.tours.models import Tour, TourStatus
from app.modules.users.models import User
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user

Sessions = async_sessionmaker[AsyncSession]


async def _setup(
    sessions: Sessions, bookings: int, *, people: int = 1
) -> tuple[list[User], Tour, list[uuid.UUID]]:
    async with sessions() as s:
        travelers = [await make_user(s, google=True) for _ in range(people)]
        tour = await make_tour(s, await make_provider(s), status=TourStatus.published)
        ids = []
        for day in range(bookings):
            date = await make_tour_date(s, tour, days_from_now=-day)
            booking = await make_booking(
                s, travelers[day % people], tour, date, status=BookingStatus.completed
            )
            ids.append(booking.id)
        await s.commit()
    return travelers, tour, ids


async def _review(sessions: Sessions, user: User, booking_id: uuid.UUID, rating: int) -> str:
    async with sessions() as s:
        try:
            await ReviewService(s).create(user, booking_id, ReviewCreate(rating=rating))
            return "ok"
        except AppError as exc:
            return exc.code


async def _rating(sessions: Sessions, tour: Tour) -> tuple[Decimal, int]:
    async with sessions() as s:
        fresh = await s.get(Tour, tour.id)
        assert fresh is not None
        return fresh.average_rating, fresh.review_count


async def test_simultaneous_reviews_all_count(sessions: Sessions) -> None:
    travelers, tour, ids = await _setup(sessions, 6, people=6)
    ratings = [5, 5, 4, 3, 1, 1]
    results = await asyncio.gather(
        *(_review(sessions, who, i, r) for who, i, r in zip(travelers, ids, ratings, strict=True))
    )
    assert set(results) == {"ok"}
    assert await _rating(sessions, tour) == (Decimal("3.17"), 6)


async def test_double_click_makes_one_review(sessions: Sessions) -> None:
    [traveler], tour, [booking_id] = await _setup(sessions, 1)
    results = await asyncio.gather(*(_review(sessions, traveler, booking_id, 4) for _ in range(5)))
    assert Counter(results) == {"ok": 1, "REVIEW_ALREADY_EXISTS": 4}
    assert await _rating(sessions, tour) == (Decimal("4.00"), 1)


async def test_one_review_of_a_tour_from_several_bookings_at_once(sessions: Sessions) -> None:
    [traveler], tour, ids = await _setup(sessions, 4)
    results = await asyncio.gather(*(_review(sessions, traveler, i, 5) for i in ids))
    assert Counter(results) == {"ok": 1, "REVIEW_ALREADY_EXISTS": 3}
    assert await _rating(sessions, tour) == (Decimal("5.00"), 1)
