"""Payments on real, separate connections: messages, travelers and the job at the same time."""

import asyncio
import datetime as dt
import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.payments import PaymentMode
from app.core.clock import utc_now
from app.core.errors import AppError
from app.integrations.payments import BOOKING, expire_unpaid, payable_of
from app.modules.bookings.closing import close_unpaid
from app.modules.bookings.models import Booking, BookingStatus, CancelledBy, CompletedBy
from app.modules.bookings.repository import BookingRepository
from app.modules.bookings.states import BookingAction
from app.modules.bookings.workflow import apply_action
from app.modules.payments import service
from app.modules.payments.ledger import catch_up, check_ledger
from app.modules.payments.models import (
    ExchangeRate,
    Payment,
    PaymentAttempt,
    PaymentEarning,
    PaymentRefund,
)
from app.modules.payments.ports import GatewayUnavailable, RateQuote
from app.modules.payments.rates import TRY_AGAIN, current, refresh_rate
from app.modules.payments.refunds import refund_by_admin
from app.modules.tours.models import Tour, TourDate, TourStatus
from app.modules.users.models import UserRole
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.payments import Payments, Slow

Sessions = async_sessionmaker[AsyncSession]
S = BookingStatus


class World:
    def __init__(self, sessions: Sessions) -> None:
        self.sessions, self.pay = sessions, Payments()
        self.booking_id: uuid.UUID
        self.date_id: uuid.UUID

    async def setup(self) -> None:
        async with self.sessions() as s:
            provider, traveler = await make_provider(s), await make_user(s)
            tour = await make_tour(s, provider, status=TourStatus.published)
            date = await make_tour_date(s, tour)
            booking = await make_booking(s, traveler, tour, date, status=S.awaiting_payment)
            await s.commit()
            self.booking_id, self.date_id = booking.id, date.id

    async def start(self, **options: Any) -> str:
        """The link, or the error code."""
        async with self.sessions() as s:
            booking = await BookingRepository(s).get(self.booking_id)
            assert booking is not None
            try:
                return await service.start(
                    s, self.pay.context, payable_of(booking, booking.tour), **options
                )
            except AppError as exc:
                return exc.code

    async def tell(self, found: Any) -> str:
        async with self.sessions() as s:
            body, query = self.pay.message(found)
            return await service.handle_callback(s, self.pay.context, body, query)

    async def ask(self) -> str:
        async with self.sessions() as s:
            return await service.ask(s, self.pay.context, BOOKING, self.booking_id, "check")

    async def cancel(self) -> str:
        async with self.sessions() as s:
            try:
                await apply_action(
                    s, await s.get_one(Booking, self.booking_id), BookingAction.cancel,
                    actor_id=None, request=None, cancelled_by=CancelledBy.traveler,
                )  # fmt: skip
            except AppError as exc:
                return exc.code
            await s.commit()
            return "cancelled"

    async def due(self, **ago: float) -> None:
        async with self.sessions() as s:
            await s.execute(update(Booking).values(payment_due_at=utc_now() - timedelta(**ago)))
            await s.commit()

    async def expire(self) -> int:
        return len(await expire_unpaid(self.sessions, self.pay.context))

    async def status(self) -> tuple[S, int, int]:
        """The booking's, the places it holds and the tour's count of bookings."""
        async with self.sessions() as s:
            booking = await s.get_one(Booking, self.booking_id)
            date = await s.get_one(TourDate, self.date_id)
            tour = await s.get_one(Tour, date.tour_id)
            return booking.status, date.reserved_capacity, tour.booking_count

    async def payment(self) -> Payment:
        async with self.sessions() as s:
            return (await s.execute(select(Payment))).scalar_one()


@pytest.fixture
async def world(sessions: Sessions) -> AsyncIterator[World]:
    w = World(sessions)
    await w.setup()
    yield w


async def test_two_tabs_make_one_payment(world: World) -> None:
    await world.start()  # so that the rate is known, and both tabs race for the rows only
    async with world.sessions() as s:
        await s.execute(update(PaymentAttempt).values(status="closed", checkout_url=None))
        await s.commit()
    answers = await asyncio.gather(*(world.start() for _ in range(4)))
    links = {a for a in answers if a.startswith("http")}
    assert len(links) == 1 and set(answers) - links <= {"PAYMENT_STARTING"}
    assert len(world.pay.gateway.orders) == 2


async def test_the_first_tabs_ever_race_too(world: World) -> None:
    answers = await asyncio.gather(*(world.start() for _ in range(4)))
    links = {a for a in answers if a.startswith("http")}
    assert len(links) == 1 and set(answers) - links <= {"PAYMENT_STARTING"}


async def test_no_row_is_locked_while_the_gateway_makes_a_page(world: World) -> None:
    gateway: Any = world.pay.gateway
    slow = Slow(gateway.create_checkout)
    gateway.create_checkout = slow
    starting = asyncio.create_task(world.start())
    await slow.asked.wait()
    async with asyncio.timeout(5):
        assert await world.start() == "PAYMENT_STARTING"
        assert await world.cancel() == "cancelled"
    slow.go.set()
    assert (await starting).startswith("http")
    assert await world.tell(world.pay.pay()) == "paid_late"
    assert await world.status() == (S.cancelled, 0, 0)


async def test_the_same_message_many_times_at_once(world: World) -> None:
    await world.start()
    found = world.pay.pay()
    outcomes = await asyncio.gather(*(world.tell(found) for _ in range(5)), world.ask())
    assert outcomes.count("paid") in (1, 2)  # the question says "paid" too
    assert set(outcomes) <= {"paid", "duplicate", "known"}
    assert await world.status() == (S.accepted, 2, 1)
    assert (await world.payment()).needs_attention is None and world.pay.alerts == []


async def test_a_payment_and_a_cancellation_at_once(world: World) -> None:
    await world.start()
    told, cancelled = await asyncio.gather(world.tell(world.pay.pay()), world.cancel())
    status = await world.status()
    payment = await world.payment()
    assert payment.state == "paid"
    assert cancelled == "cancelled" and status == (S.cancelled, 0, 0)
    # Cancelled first: the money came too late. Paid first: a paid booking was cancelled.
    async with world.sessions() as s:
        [refund] = (await s.execute(select(PaymentRefund))).scalars()
    assert (told, refund.reason) in (("paid_late", "paid_late"), ("paid", "cancelled"))
    assert refund.amount_minor == payment.amount_minor


async def test_a_refund_and_the_closing_at_once(world: World) -> None:
    """Whichever is first, the provider gets their part of what stays, once."""
    await world.start()
    await world.tell(world.pay.pay())
    payment = await world.payment()
    async with world.sessions() as s:
        admin = await make_user(s, role=UserRole.admin)
        booking = await s.get_one(Booking, world.booking_id)
        tour = await s.get_one(Tour, booking.tour_id)
        booking.tour_date_id = (await make_tour_date(s, tour, days_from_now=-3)).id
        await s.commit()

    async def give() -> None:
        async with world.sessions() as s:
            await refund_by_admin(
                s, world.pay.context, payment.id, 100_000, 500_000, "Sorry", admin.id
            )

    async def complete() -> None:
        async with world.sessions() as s:
            booking = await s.get_one(Booking, world.booking_id)
            await apply_action(
                s, booking, BookingAction.complete, actor_id=None, request=None,
                by=CompletedBy.provider,
            )  # fmt: skip
            await s.commit()

    async def look() -> int:
        return await catch_up(world.sessions, world.pay.context)

    await asyncio.gather(give(), complete(), look(), look())
    async with world.sessions() as s:
        earning = (await s.execute(select(PaymentEarning))).scalar_one()
    assert (earning.kept_minor, earning.share_minor) == (400_000, 360_000)
    assert await catch_up(world.sessions, world.pay.context) == 0
    assert await check_ledger(world.sessions, world.pay.context) == 0


# --- the job -----------------------------------------------------------------------------------


async def test_an_unpaid_booking_expires_after_the_grace_time(world: World) -> None:
    await world.start()
    await world.due(minutes=14)
    assert await world.expire() == 0
    await world.due(minutes=16)
    assert await world.expire() == 1
    assert await world.status() == (S.expired, 0, 0)
    async with world.sessions() as s:
        assert (await s.get_one(Booking, world.booking_id)).expired_reason == "payment_timeout"
    assert await world.expire() == 0
    assert await world.tell(world.pay.pay()) == "paid_late"


async def test_the_job_finds_a_payment_whose_message_was_lost(world: World) -> None:
    await world.start()
    world.pay.pay()
    await world.due(minutes=16)
    assert await world.expire() == 0
    assert await world.status() == (S.accepted, 2, 1)


async def test_the_job_waits_for_an_answer_but_not_for_ever(world: World) -> None:
    await world.start()

    async def down(_: str) -> Any:
        raise GatewayUnavailable

    gateway: Any = world.pay.gateway
    gateway.find_by_order = down
    await world.due(hours=23)
    assert await world.expire() == 0
    await world.due(hours=25)
    assert await world.expire() == 1


async def test_a_payment_that_is_never_decided_keeps_no_other_waiting(world: World) -> None:
    """The time runs out after the first question. The next run starts with any of them."""
    async with world.sessions() as s:
        booking = await s.get_one(Booking, world.booking_id)
        date = await s.get_one(TourDate, world.date_id)
        tour, traveler = await s.get_one(Tour, booking.tour_id), await make_user(s)
        for _ in range(4):
            await make_booking(s, traveler, tour, date, status=S.awaiting_payment)
        await s.commit()
    await world.due(hours=1)
    first = set()

    async def ask(_: AsyncSession, booking_id: uuid.UUID) -> Any:
        first.add(booking_id)
        await asyncio.sleep(0.01)
        return "unknown"

    for _ in range(60):
        await close_unpaid(
            world.sessions, ask, grace=service.GRACE, give_up=service.PATIENCE, seconds=0.005
        )
    assert len(first) == 5


async def test_bookings_expire_with_payments_switched_off(world: World) -> None:
    world.pay.context.mode = world.pay.context.gateway = None
    await world.due(minutes=16)
    assert await world.expire() == 1


async def test_a_message_during_the_job_wins(world: World) -> None:
    await world.start()
    await world.due(minutes=16)
    gateway: Any = world.pay.gateway

    async def nothing(_: str) -> None:
        return None

    slow = Slow(nothing)
    gateway.find_by_order = slow
    job = asyncio.create_task(world.expire())
    await slow.asked.wait()
    assert await world.tell(world.pay.pay()) == "paid"
    slow.go.set()
    assert await job == 0
    assert await world.status() == (S.accepted, 2, 1)


# --- the last question about a page that ended -------------------------------------------------


def _hours_later(world: World, hours: float) -> None:
    later = utc_now() + timedelta(hours=hours)
    world.pay.context.clock = lambda: later


async def _ask_last(world: World) -> int:
    return await service.ask_about_ended(world.sessions, world.pay.context)


def _count_questions(world: World) -> list[str]:
    gateway: Any = world.pay.gateway
    real, asked = gateway.find_by_order, []

    async def find(order_id: str) -> Any:
        asked.append(order_id)
        return await real(order_id)

    gateway.find_by_order = find
    return asked


@pytest.mark.parametrize("closed_by", ["traveler", "deadline"])
async def test_a_payment_for_a_closed_booking_is_found_without_its_message(
    world: World, closed_by: str
) -> None:
    await world.start()
    if closed_by == "traveler":
        assert await world.cancel() == "cancelled"
    else:
        await world.due(minutes=16)
        assert await world.expire() == 1
    world.pay.pay()  # and the message never comes
    assert await _ask_last(world) == 0  # the page may still be open

    _hours_later(world, 48)
    assert await _ask_last(world) == 1
    assert (await world.payment()).state == "paid"
    async with world.sessions() as s:
        refund = (await s.execute(select(PaymentRefund))).scalar_one()
    assert (refund.reason, refund.amount_minor) == ("paid_late", 500_000)
    assert await _ask_last(world) == 0


async def test_a_second_payment_is_found_without_its_message(world: World) -> None:
    await world.start()
    first = world.pay.last_order
    await world.start(fresh=True)
    assert await world.tell(world.pay.pay()) == "paid"
    second = world.pay.pay(first)
    _hours_later(world, 48)
    assert await _ask_last(world) == 1
    async with world.sessions() as s:
        refund = (await s.execute(select(PaymentRefund))).scalar_one()
    assert (refund.reason, refund.transaction_id) == ("paid_twice", second.id)


@pytest.mark.parametrize("tried", [False, True])
async def test_a_page_nobody_paid_is_asked_about_once(world: World, tried: bool) -> None:
    await world.start()
    assert await world.cancel() == "cancelled"
    if tried:
        world.pay.pay(success=False)
    asked = _count_questions(world)
    _hours_later(world, 48)
    assert await _ask_last(world) == 0 and await _ask_last(world) == 0
    assert len(asked) == 1
    assert (await world.payment()).state == "unpaid" and world.pay.alerts == []


async def test_without_an_answer_it_asks_again(world: World) -> None:
    await world.start()
    assert await world.cancel() == "cancelled"
    world.pay.pay()
    gateway: Any = world.pay.gateway
    real = gateway.find_by_order

    async def down(_: str) -> Any:
        raise GatewayUnavailable

    gateway.find_by_order = down
    _hours_later(world, 48)
    assert await _ask_last(world) == 0 and world.pay.alerts == []
    gateway.find_by_order = real
    assert await _ask_last(world) == 1


@pytest.mark.parametrize("why", ["down", "pending"])
async def test_our_team_hears_of_a_page_that_stays_unclear(world: World, why: str) -> None:
    await world.start()
    assert await world.cancel() == "cancelled"
    pending = replace(world.pay.pay(), success=False, pending=True)
    asked: list[str] = []

    async def find(order_id: str) -> Any:
        asked.append(order_id)
        if why == "down":
            raise GatewayUnavailable
        return pending

    gateway: Any = world.pay.gateway
    gateway.find_by_order = find
    for hours, alerts in ((48, 0), (24 * 9, 1), (24 * 10, 1)):
        _hours_later(world, hours)
        assert await _ask_last(world) == 0
        assert len(world.pay.alerts) == alerts
    assert len(asked) == 2 and asked[0] in world.pay.alerts[0][2]


async def test_two_runs_at_once_return_the_money_once(world: World) -> None:
    await world.start()
    assert await world.cancel() == "cancelled"
    world.pay.pay()
    _hours_later(world, 48)
    await asyncio.gather(*(_ask_last(world) for _ in range(4)))
    async with world.sessions() as s:
        assert len(list((await s.execute(select(PaymentRefund))).scalars())) == 1


async def test_a_page_that_fails_does_not_stop_the_others(world: World) -> None:
    await world.start()
    broken = world.pay.last_order
    await world.start(fresh=True)
    assert await world.cancel() == "cancelled"
    world.pay.pay()
    gateway: Any = world.pay.gateway
    real = gateway.find_by_order

    async def find(order_id: str) -> Any:
        if order_id == broken:
            raise RuntimeError
        return await real(order_id)

    gateway.find_by_order = find
    _hours_later(world, 48)
    assert await _ask_last(world) == 1


async def test_nothing_is_asked_while_payments_are_off_or_in_the_other_mode(world: World) -> None:
    await world.start()
    asked = _count_questions(world)
    _hours_later(world, 48)
    context = world.pay.context
    context.mode = PaymentMode.live
    assert await _ask_last(world) == 0
    context.mode = None
    assert await _ask_last(world) == 0
    assert asked == []


# --- the rate ----------------------------------------------------------------------------------


class Source:
    def __init__(self, *quotes: tuple[str, int]) -> None:
        self.quotes = list(quotes)

    async def fetch(self, base: str, quote: str) -> RateQuote:
        rate, days_ago = self.quotes.pop(0)
        return RateQuote(Decimal(rate), utc_now().date() - timedelta(days=days_ago))


async def _age(sessions: Sessions) -> None:
    async with sessions() as s:
        await s.execute(update(ExchangeRate).values(created_at=utc_now() - timedelta(hours=21)))
        await s.commit()


async def _rates(sessions: Sessions) -> list[tuple[Decimal, str]]:
    async with sessions() as s:
        stmt = select(ExchangeRate.rate, ExchangeRate.status).order_by(ExchangeRate.day)
        return [(row[0], row[1]) for row in await s.execute(stmt)]


async def test_the_rate_job_fetches_about_once_a_day(sessions: Sessions) -> None:
    pay = Payments(rates=Source(("50", 1), ("51", 0), ("51", 0)))
    assert await refresh_rate(sessions, pay.context) == 1
    assert await refresh_rate(sessions, pay.context) == 0  # not asked again so soon
    await _age(sessions)
    assert await refresh_rate(sessions, pay.context) == 1
    await _age(sessions)
    assert await refresh_rate(sessions, pay.context) == 0  # the same day's rate
    assert await _rates(sessions) == [(Decimal(50), "active"), (Decimal(51), "active")]
    assert pay.alerts == []


async def test_a_rate_that_jumps_is_held(sessions: Sessions) -> None:
    pay = Payments(rates=Source(("50", 1), ("70", 0)))
    await refresh_rate(sessions, pay.context)
    await _age(sessions)
    assert await refresh_rate(sessions, pay.context) == 1
    assert await _rates(sessions) == [(Decimal(50), "active"), (Decimal(70), "held")]
    [(kind, _, text)] = pay.alerts
    assert kind == "exchange_rate" and "50" in text and "70" in text


async def test_a_stale_rate_is_reported(sessions: Sessions) -> None:
    pay = Payments(rates=Source(("50", 4)))
    await refresh_rate(sessions, pay.context)
    assert [kind for kind, _, _ in pay.alerts] == ["exchange_rate_old"]


async def test_the_rate_job_rests_while_payments_are_off(sessions: Sessions) -> None:
    pay = Payments(rates=Source(), mode=None)
    assert await refresh_rate(sessions, pay.context) == 0
    async with sessions() as s:
        assert (await s.execute(select(func.count(ExchangeRate.id)))).scalar_one() == 0


def test_the_job_gives_up_within_a_day() -> None:
    assert dt.timedelta(minutes=15) == service.GRACE and dt.timedelta(hours=24) == service.PATIENCE


async def test_a_rate_from_the_future_is_not_believed(sessions: Sessions) -> None:
    pay = Payments(rates=Source(("50", -400)))
    with pytest.raises(ValueError, match="future"):
        await refresh_rate(sessions, pay.context)
    assert await _rates(sessions) == []


async def test_people_who_wait_for_a_rate_share_one_question(sessions: Sessions) -> None:
    """And no connection is held while the service answers."""
    pay = Payments()
    slow = Slow(Source(("50", 0)).fetch)
    pay.context.rates.fetch = slow  # type: ignore[union-attr, method-assign]
    opened = [sessions() for _ in range(5)]
    tasks = [asyncio.create_task(current(s, pay.context, "USD")) for s in opened]
    await slow.asked.wait()
    await asyncio.sleep(0.05)
    assert not any(s.in_transaction() for s in opened)
    slow.go.set()
    assert {found.rate for found in await asyncio.gather(*tasks) if found} == {Decimal(50)}
    for s in opened:
        await s.close()


async def test_a_rate_service_that_fails_is_left_alone_for_a_while(sessions: Sessions) -> None:
    asked = 0

    class Down:
        async def fetch(self, base: str, quote: str) -> RateQuote:
            nonlocal asked
            asked += 1
            raise ValueError("down")

    pay = Payments(rates=Down())
    async with sessions() as s:
        for _ in range(3):
            assert await current(s, pay.context, "USD") is None
        assert asked == 1
        pay.context.clock = lambda: utc_now() + TRY_AGAIN
        assert await current(s, pay.context, "USD") is None
    assert asked == 2
