"""Payouts on real, separate connections: two admins, refunds and receipts at the same time."""

import asyncio
import uuid
from collections.abc import AsyncIterator, Callable
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.core.errors import AppError
from app.modules.bookings.models import Booking, CompletedBy
from app.modules.bookings.states import BookingAction
from app.modules.bookings.workflow import apply_action
from app.modules.payments import payouts
from app.modules.payments.ledger import catch_up, check_ledger
from app.modules.payments.models import PaymentEarning, Payout, PayoutLine
from app.modules.payments.refunds import refund_by_admin
from app.modules.tours.models import Tour
from app.modules.users.models import UserRole
from tests.factories import make_tour_date, make_user
from tests.integration.test_payment_races import Sessions, World


class PayoutRaces(World):
    """One provider with one booking that is ready to be paid."""

    payee_id: uuid.UUID
    admin_id: uuid.UUID

    async def setup(self) -> None:
        await super().setup()
        await self.start()
        await self.tell(self.pay.pay())
        async with self.sessions() as s:
            self.admin_id = (await make_user(s, role=UserRole.admin)).id
            booking = await s.get_one(Booking, self.booking_id)
            tour = await s.get_one(Tour, booking.tour_id)
            booking.tour_date_id = (await make_tour_date(s, tour, days_from_now=-3)).id
            await s.commit()
        async with self.sessions() as s:
            await apply_action(
                s, await s.get_one(Booking, self.booking_id), BookingAction.complete,
                actor_id=None, request=None, by=CompletedBy.provider,
            )  # fmt: skip
            await s.commit()
        await catch_up(self.sessions, self.pay.context)
        async with self.sessions() as s:
            await s.execute(update(PaymentEarning).values(ready_at=PaymentEarning.closed_at))
            await s.commit()
            self.payee_id = (await self.newest(s)).payee_id

    async def newest(self, s: AsyncSession) -> PaymentEarning:
        stmt = select(PaymentEarning).order_by(PaymentEarning.id.desc()).limit(1)
        return (await s.execute(stmt)).scalar_one()

    async def do(self, action: Callable[..., Any], *args: Any, **options: Any) -> Any:
        """In a session of its own: the payout, or the error code."""
        async with self.sessions() as s:
            try:
                payout = await action(s, self.pay.context, *args, **options)
                await s.commit()
            except AppError as exc:
                return exc.code
            return payout

    async def prepare(self) -> Any:
        return await self.do(payouts.prepare, self.payee_id, None, self.admin_id)

    async def issue(self, payout: Payout, **options: Any) -> Any:
        today = utc_now().date()
        return await self.do(payouts.issue, payout.id, today, "TT-1", self.admin_id, **options)


@pytest.fixture
async def world(sessions: Sessions) -> AsyncIterator[PayoutRaces]:
    w = PayoutRaces(sessions)
    await w.setup()
    yield w
    assert await catch_up(sessions, w.pay.context) == 0
    assert await check_ledger(sessions, w.pay.context) == 0


async def test_two_admins_prepare_the_same_money_once(world: PayoutRaces) -> None:
    made = await asyncio.gather(*(world.prepare() for _ in range(5)))
    assert sorted(isinstance(p, Payout) for p in made) == [False] * 4 + [True]
    assert {p for p in made if isinstance(p, str)} == {"PAYOUT_NOTHING_READY"}
    async with world.sessions() as s:
        assert len(list((await s.execute(select(PayoutLine))).scalars())) == 1


async def test_one_draft_is_issued_once(world: PayoutRaces) -> None:
    draft = await world.prepare()
    made = await asyncio.gather(*(world.issue(draft) for _ in range(4)))
    assert [p.number[-4:] for p in made if isinstance(p, Payout)] == ["0001"]
    assert {p for p in made if isinstance(p, str)} == {"INVALID_STATE_TRANSITION"}


async def test_a_receipt_and_its_cancellation_at_once(world: PayoutRaces) -> None:
    draft = await world.prepare()
    issued, cancelled = await asyncio.gather(
        world.issue(draft), world.do(payouts.cancel, draft.id, "Oops", world.admin_id)
    )
    assert isinstance(cancelled, Payout)  # as a draft or as a receipt
    assert isinstance(issued, Payout) == (cancelled.number is not None)
    assert isinstance(await world.prepare(), Payout)


async def test_a_refund_and_the_receipt_at_once(world: PayoutRaces) -> None:
    """Either the receipt is refused, or the refund makes the next payout smaller."""
    draft = await world.prepare()
    async with world.sessions() as s:
        payment_id = (await world.newest(s)).payment_id

    async def give() -> None:
        async with world.sessions() as s:
            await refund_by_admin(
                s, world.pay.context, payment_id, 100_000, 500_000, "Sorry", world.admin_id
            )

    issued, _ = await asyncio.gather(world.issue(draft), give())
    await catch_up(world.sessions, world.pay.context)
    async with world.sessions() as s:
        assert (await world.newest(s)).share_minor == 360_000
        now = await s.get_one(Payout, draft.id)
    if issued == "PAYOUT_CHANGED":
        assert now.status == "draft"
    else:
        assert (now.status, now.total_minor) == ("issued", 450_000)


async def test_receipts_have_every_number_once(sessions: Sessions) -> None:
    worlds = [PayoutRaces(sessions) for _ in range(4)]
    for w in worlds:
        await w.setup()
    drafts = [await w.prepare() for w in worlds]
    made = await asyncio.gather(*(w.issue(d) for w, d in zip(worlds, drafts, strict=True)))
    year = utc_now().year
    assert sorted(p.number for p in made) == [f"TEST-PO-{year}-000{n}" for n in (1, 2, 3, 4)]
