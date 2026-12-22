"""Migration 0025: up with bookings in place, and down with bookings that wait for a payment."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.modules.bookings.models import BookingStatus
from app.modules.tours.models import TourStatus
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.integration.test_audit_migration import _migrate

FOUND = text("SELECT id, status::text, expired_reason FROM bookings")


async def test_down_and_up_again(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with sessions() as s:
        provider, traveler = await make_provider(s), await make_user(s)
        tour = await make_tour(s, provider, status=TourStatus.published)
        date = await make_tour_date(s, tour)
        S = BookingStatus
        waiting = await make_booking(s, traveler, tour, date, status=S.awaiting_payment)
        unpaid = await make_booking(
            s, traveler, tour, date, status=S.expired, expired_reason="payment_timeout",
            payment_required=True,
        )  # fmt: skip
        accepted = await make_booking(s, traveler, tour, date, status=S.accepted)
        await s.commit()
    await _migrate(engine, "downgrade", "0024")
    try:
        async with engine.connect() as conn:
            assert {tuple(row) for row in await conn.execute(FOUND)} == {
                (waiting.id, "pending", None),
                (unpaid.id, "expired", "no_answer"),
                (accepted.id, "accepted", None),
            }
            labels = await conn.execute(text("SELECT unnest(enum_range(NULL::booking_status))"))
            assert "awaiting_payment" not in set(labels.scalars())
    finally:
        await _migrate(engine, "upgrade", "head")
    columns = text(
        "SELECT DISTINCT payment_required, payment_due_at, commission_percent FROM bookings"
    )
    switches = text("SELECT DISTINCT online_payments FROM provider_profiles")
    async with engine.connect() as conn:
        assert [tuple(row) for row in await conn.execute(columns)] == [(False, None, None)]
        assert list((await conn.execute(switches)).scalars()) == [False]
