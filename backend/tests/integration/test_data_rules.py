"""Rules between rows that the database keeps, whatever the code does."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import violated_constraint
from app.modules.bookings.models import Booking, BookingStatus
from tests.factories import (
    make_booking,
    make_provider,
    make_review,
    make_tour,
    make_tour_date,
    make_user,
)


@pytest.fixture
async def booking(db_session: AsyncSession) -> Booking:
    provider = await make_provider(db_session)
    tour = await make_tour(db_session, provider)
    date = await make_tour_date(db_session, tour, days_from_now=-3)
    traveler = await make_user(db_session)
    return await make_booking(db_session, traveler, tour, date, status=BookingStatus.completed)


async def _refused(session: AsyncSession, row: Any, constraint: str, **changes: Any) -> None:
    for name, value in changes.items():
        setattr(row, name, value)
    with pytest.raises(IntegrityError) as exc:
        await session.flush()
    assert violated_constraint(exc.value) == constraint


async def test_a_booking_is_for_a_date_of_its_tour(
    db_session: AsyncSession, booking: Booking
) -> None:
    other = await make_tour(db_session, await make_provider(db_session))
    await _refused(db_session, booking, "fk_bookings_tour_date_of_tour", tour_id=other.id)


async def test_a_booking_has_a_price(db_session: AsyncSession, booking: Booking) -> None:
    price = {"unit_price": Decimal(-5), "total_price": Decimal(-5) * booking.number_of_travelers}
    await _refused(db_session, booking, "ck_bookings_price_positive", **price)


async def test_a_review_is_of_its_bookings_tour(db_session: AsyncSession, booking: Booking) -> None:
    review = await make_review(db_session, booking)
    other = await make_tour(db_session, await make_provider(db_session))
    await _refused(db_session, review, "fk_reviews_booking_of_traveler", tour_id=other.id)


async def test_a_review_is_by_its_bookings_traveler(
    db_session: AsyncSession, booking: Booking
) -> None:
    review = await make_review(db_session, booking)
    other = await make_user(db_session)
    await _refused(db_session, review, "fk_reviews_booking_of_traveler", traveler_id=other.id)


async def test_a_date_ends_after_it_starts(db_session: AsyncSession) -> None:
    tour = await make_tour(db_session, await make_provider(db_session))
    date = await make_tour_date(db_session, tour)
    early = date.starts_at - timedelta(minutes=1)
    await _refused(db_session, date, "ck_tour_dates_ends_after_start", ends_at=early)
