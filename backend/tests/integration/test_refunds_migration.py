"""Migration 0026: what PY1 left for a person to return becomes a refund."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.modules.bookings.models import BookingStatus
from app.modules.payments.models import Payment, PaymentAttempt, PaymentCallback
from app.modules.payments.split import split
from app.modules.tours.models import TourStatus
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.integration.test_audit_migration import _migrate

S = BookingStatus


async def test_what_is_owed_becomes_refunds(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession]
) -> None:
    now = utc_now()
    async with sessions() as s:
        provider, traveler = await make_provider(s), await make_user(s)
        assert provider.provider_profile is not None
        tour = await make_tour(s, provider, status=TourStatus.published)
        date = await make_tour_date(s, tour)
        owner = provider.provider_profile.id

        async def paid(name: str, status: S, twice: bool = False, **fields: Any) -> Payment:
            booking = await make_booking(s, traveler, tour, date, status=status, **fields)
            payment = Payment(
                reference_type="booking", reference_id=booking.id, payer_id=traveler.id,
                payee_id=owner, mode="test", price_minor=10_000, price_currency="USD",
                rate=Decimal("50.01"), rate_day=now.date(), amount_minor=500_101,
                currency="EGP", commission_percent=10, state="paid", paid_at=now,
            )  # fmt: skip
            s.add(payment)
            await s.flush()
            for index in range(2 if twice else 1):
                s.add(
                    PaymentAttempt(
                        payment_id=payment.id, gateway="fake", mode="test", status="paid",
                        gateway_order_id=f"o-{name}-{index}",
                        gateway_transaction_id=f"{name}-{index}",
                        expires_at=now, finished_at=now + timedelta(seconds=index),
                    )
                )  # fmt: skip
            return payment

        gone = {"cancelled_at": now, "cancelled_by": "traveler"}
        half = {"penalty_percent": 50, "penalty_amount": Decimal("50.00")}
        free = {"penalty_percent": 0, "penalty_amount": Decimal(0)}
        everything = {"penalty_percent": 100, "penalty_amount": Decimal("100.00")}
        await paid("fine", S.accepted)
        await paid("half", S.cancelled, **gone, **half)
        await paid("all", S.cancelled, **gone, **everything)
        late = await paid("late", S.cancelled, **gone, **free)
        late.needs_attention = "paid_late"
        twice = await paid("twice", S.accepted, twice=True)
        twice.needs_attention = "paid_twice"
        s.add(  # the first page of it was paid once more, which only the message says
            PaymentCallback(
                gateway="fake", signature="x", mode="test", order_id="o-twice-0",
                transaction_id="twice-again", amount_minor=500_101, currency="EGP",
                outcome="paid_twice", payment_id=twice.id,
            )
        )  # fmt: skip
        await s.commit()

    await _migrate(engine, "downgrade", "0025")
    await _migrate(engine, "upgrade", "head")
    refunds = text(
        "SELECT transaction_id, amount_minor, reason, status, id::text FROM payment_refunds"
    )
    flags = text("SELECT count(*) FROM payments WHERE needs_attention IS NOT NULL")
    async with engine.connect() as conn:
        rows = [tuple(row) for row in await conn.execute(refunds)]
        assert {row[:4] for row in rows} == {
            ("half-0", split(500_101, 10_000, 5_000, 10).refund, "cancelled", "due"),
            ("late-0", 500_101, "paid_late", "due"),
            ("twice-1", 500_101, "paid_twice", "due"),
            ("twice-again", 500_101, "paid_twice", "due"),
        }
        assert all(row[4].startswith("00000000-") for row in rows)  # before any later one
        assert (await conn.execute(flags)).scalar_one() == 0

    # Back again: a person has to return the money, and the payments say so.
    await _migrate(engine, "downgrade", "0025")
    try:
        async with engine.connect() as conn:
            assert (await conn.execute(flags)).scalar_one() == 2
    finally:
        await _migrate(engine, "upgrade", "head")
