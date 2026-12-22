"""Migration 0027 only makes the tables. The first catch-up fills them for older payments."""

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.modules.bookings.models import BookingStatus
from app.modules.payments.ledger import catch_up, check_ledger
from app.modules.payments.models import Payment, PaymentEarning, PaymentRefund
from app.modules.tours.models import TourStatus
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.integration.test_audit_migration import _migrate
from tests.payments import Payments


async def test_older_payments_are_filled_in(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession]
) -> None:
    now = utc_now()
    async with sessions() as s:
        provider, traveler = await make_provider(s), await make_user(s)
        assert provider.provider_profile is not None
        tour = await make_tour(s, provider, status=TourStatus.published)
        booking = await make_booking(
            s, traveler, tour, await make_tour_date(s, tour), status=BookingStatus.cancelled,
            cancelled_at=now, cancelled_by="traveler",
            penalty_percent=50, penalty_amount=Decimal("50.00"),
        )  # fmt: skip
        payment = Payment(
            reference_type="booking", reference_id=booking.id, payer_id=traveler.id,
            payee_id=provider.provider_profile.id, mode="test", price_minor=10_000,
            price_currency="USD", rate=Decimal(50), rate_day=now.date(), amount_minor=500_000,
            currency="EGP", commission_percent=10, state="paid", paid_at=now,
        )  # fmt: skip
        s.add(payment)
        await s.flush()
        s.add(
            PaymentRefund(
                payment_id=payment.id, gateway="fake", transaction_id="t", amount_minor=250_000,
                reason="cancelled", status="done", gateway_refund_id="r", done_at=now,
            )
        )  # fmt: skip
        await s.commit()

    await _migrate(engine, "downgrade", "0026")
    await _migrate(engine, "upgrade", "head")
    context = Payments().context
    assert await catch_up(sessions, context) == 1
    assert await catch_up(sessions, context) == 0
    assert await check_ledger(sessions, context) == 0
    async with sessions() as s:
        earning = (await s.execute(select(PaymentEarning))).scalar_one()
    assert (earning.kept_minor, earning.share_minor) == (250_000, 225_000)
    assert earning.closed_at == now
