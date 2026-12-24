"""Sending refunds on real connections, with a gateway that fails in every way it can."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.core.errors import AppError
from app.modules.payments.models import Payment, PaymentRefund
from app.modules.payments.ports import GatewayRefused, GatewayTransaction, GatewayUnavailable
from app.modules.payments.refund_step import ASK_AGAIN, CLAIM, MAX_TRIES, REFUSED_AGAIN, RefundStep
from app.modules.payments.refunds import finish_by_hand, refund_by_admin, retry_refund
from app.modules.users.models import UserRole
from tests.factories import make_user
from tests.integration.test_payment_races import World
from tests.payments import Slow

Sessions = async_sessionmaker[AsyncSession]


class Refunding(World):
    """One paid booking, cancelled, whose refund waits to be sent."""

    def __init__(self, sessions: Sessions) -> None:
        super().__init__(sessions)
        self.now = utc_now()
        self.pay.context.clock = self.clock
        self.step = RefundStep(lambda: self.pay.context)
        self.sent = 0

    def clock(self) -> datetime:
        return self.now

    async def setup(self) -> None:
        await super().setup()
        await self.start()
        self.paid = self.pay.pay()
        assert await self.tell(self.paid) == "paid"
        assert await self.cancel() == "cancelled"
        self.now = utc_now()
        gateway: Any = self.pay.gateway
        self.really = gateway.refund

        async def count(transaction_id: str, amount: int) -> GatewayTransaction:
            self.sent += 1
            return await self.really(transaction_id, amount)  # type: ignore[no-any-return]

        gateway.refund = count

    def on(self, name: str, do: Any) -> None:
        setattr(self.pay.gateway, name, do)

    async def run(self, later: timedelta = timedelta(0)) -> PaymentRefund:
        """Everything that is due at that time."""
        self.now += later
        while (await self.step.run(self.sessions)).done:
            pass
        return await self.refund()

    async def refund(self) -> PaymentRefund:
        async with self.sessions() as s:
            stmt = select(PaymentRefund).order_by(PaymentRefund.id).limit(1)
            return (await s.execute(stmt)).scalar_one()

    async def went_back(self) -> int:
        return (await self.pay.gateway.get_transaction(self.paid.id)).refunded_minor


@pytest.fixture
async def world(sessions: Sessions) -> AsyncIterator[Refunding]:
    w = Refunding(sessions)
    await w.setup()
    yield w


async def test_it_is_sent_once(world: Refunding) -> None:
    assert (await world.run()).status == "done"
    assert (await world.step.run(world.sessions)).next_due is None
    assert (world.sent, await world.went_back()) == (1, 500_000)


async def test_several_workers_send_it_once(world: Refunding) -> None:
    await asyncio.gather(*(world.step.run(world.sessions) for _ in range(5)))
    assert (world.sent, (await world.refund()).status) == (1, "done")


async def test_the_answer_was_lost_after_the_work(world: Refunding) -> None:
    async def lost(transaction_id: str, amount: int) -> Any:
        await world.really(transaction_id, amount)
        raise GatewayUnavailable

    world.on("refund", lost)
    refund = await world.run()
    assert (refund.status, refund.problem) == ("sending", "no_answer")
    assert refund.next_try_at == world.now + ASK_AGAIN
    world.on("refund", None)  # calling it now would fail
    assert (await world.run(ASK_AGAIN)).status == "done"
    assert await world.went_back() == 500_000


async def test_the_question_was_lost_before_the_work(world: Refunding) -> None:
    good: Any = world.pay.gateway.refund

    async def lost(*_: Any) -> Any:
        raise GatewayUnavailable

    world.on("refund", lost)
    assert (await world.run()).status == "sending"
    world.on("refund", good)
    assert (await world.run(ASK_AGAIN - timedelta(seconds=1))).status == "sending"  # not so soon
    refund = await world.run(timedelta(seconds=1))
    assert (refund.status, refund.tries, world.sent) == ("done", 2, 1)


async def test_a_crash_while_it_is_sent_looks_like_a_lost_answer(world: Refunding) -> None:
    async def crash(transaction_id: str, amount: int) -> Any:
        await world.really(transaction_id, amount)
        raise RuntimeError("the process is gone")

    world.on("refund", crash)
    assert (await world.run()).status == "sending"
    assert (await world.run(ASK_AGAIN)).status == "done"
    assert await world.went_back() == 500_000


async def test_nothing_is_sent_without_knowing_the_total(world: Refunding) -> None:
    async def down(_: str) -> Any:
        raise GatewayUnavailable

    good: Any = world.pay.gateway.get_transaction
    world.on("get_transaction", down)
    refund = await world.run()
    assert (refund.status, refund.tries, world.sent) == ("due", 0, 0)
    world.on("get_transaction", good)
    assert (await world.run(ASK_AGAIN)).status == "done"


async def test_a_gateway_that_never_says_the_total(world: Refunding) -> None:
    async def down(_: str) -> Any:
        raise GatewayUnavailable

    world.on("get_transaction", down)
    assert (await world.run(timedelta(days=4))).status == "due"
    refund = await world.run(timedelta(days=2))
    assert (refund.status, refund.problem, world.sent) == ("needs_attention", "unclear", 0)
    [(_, _, text)] = world.pay.alerts
    assert str(world.booking_id) in text


async def test_a_refusal_is_tried_once_a_day_and_then_a_person_decides(world: Refunding) -> None:
    tries = 0

    async def poor(*_: Any) -> Any:
        nonlocal tries
        tries += 1
        raise GatewayRefused(400)

    world.on("refund", poor)
    refund = await world.run()
    assert (refund.status, refund.problem) == ("due", "refused_400")
    assert (await world.run(timedelta(hours=23))).tries == 1
    await world.run(timedelta(hours=1))
    for _ in range(MAX_TRIES - 2):
        assert (await world.refund()).status == "due"
        await world.run(REFUSED_AGAIN)
    refund = await world.run(timedelta(days=30))
    assert (refund.status, refund.tries, tries) == ("needs_attention", MAX_TRIES, MAX_TRIES)
    assert (await world.payment()).needs_attention == "refund_failed"
    assert [subject for _, subject, _ in world.pay.alerts] == [
        "The payment company refused a refund",
        "A refund needs your attention",
    ]


@pytest.mark.parametrize("change", [{"success": False}, {"amount_minor": 1}])
async def test_an_answer_that_says_something_else(world: Refunding, change: dict[str, Any]) -> None:
    """The payment shows no refund, so what the refund itself says decides."""

    async def odd(transaction_id: str, amount: int) -> Any:
        child = replace(world.paid, id="odd", amount_minor=amount, child=True)
        world.pay.gateway.refunds["odd"] = replace(child, **change)
        return world.pay.gateway.refunds["odd"]

    world.on("refund", odd)
    refund = await world.run()
    if "success" in change:
        assert (refund.status, refund.problem, refund.gateway_refund_id) == ("due", "refused", None)
    else:
        assert (refund.status, refund.problem) == ("needs_attention", "unexpected_total")


async def test_a_refund_under_way_is_waited_for_and_never_sent_again(world: Refunding) -> None:
    async def slow(transaction_id: str, amount: int) -> Any:
        world.sent += 1
        child = replace(world.paid, id="r", amount_minor=amount, child=True, pending=True)
        world.pay.gateway.refunds["r"] = child
        return child

    world.on("refund", slow)
    refund = await world.run()
    assert (refund.status, refund.problem, refund.gateway_refund_id) == ("sending", "waiting", "r")
    assert (await world.run(ASK_AGAIN)).status == "sending"
    refunds = world.pay.gateway.refunds
    refunds["r"] = replace(refunds["r"], pending=False)
    refund = await world.run(ASK_AGAIN)
    assert (refund.status, refund.tries, world.sent) == ("done", 1, 1)


async def test_a_full_refund_in_the_dashboard_counts(world: Refunding) -> None:
    await world.really(world.paid.id, 500_000)
    assert (await world.run()).status == "done"
    assert world.sent == 0


async def test_another_amount_in_the_dashboard_needs_a_person(world: Refunding) -> None:
    await world.really(world.paid.id, 100)
    refund = await world.run()
    assert (refund.status, refund.problem) == ("needs_attention", "unexpected_total")
    assert world.sent == 0
    [(_, subject, text)] = world.pay.alerts
    assert subject == "A refund needs your attention" and "dashboard" in text


async def test_no_row_is_locked_while_the_gateway_works(world: Refunding) -> None:
    slow = Slow(world.pay.gateway.refund)
    world.on("refund", slow)
    running = asyncio.create_task(world.step.run(world.sessions))
    await slow.asked.wait()
    async with asyncio.timeout(5):
        assert (await world.step.run(world.sessions)).done == 0
        async with world.sessions() as s:
            await s.execute(update(Payment).values(commission_percent=9))
            await s.execute(update(PaymentRefund).values(note="x"))
            await s.commit()
    slow.go.set()
    await running
    assert (await world.refund()).status == "done"
    assert timedelta(seconds=60) < CLAIM


async def test_two_refunds_of_one_payment_go_one_after_the_other(sessions: Sessions) -> None:
    world = Refunding(sessions)
    await World.setup(world)
    await world.start()
    world.paid = world.pay.pay()
    await world.tell(world.paid)
    world.now = utc_now()
    world.really = world.pay.gateway.refund

    async def give(left: int) -> str:
        async with sessions() as s:
            payment = (await s.execute(select(Payment))).scalar_one()
            try:
                await refund_by_admin(
                    s, world.pay.context, payment.id, 100_000, left, "x", uuid.uuid4()
                )
            except Exception as exc:
                return type(exc).__name__
            return "ok"

    # A double click: the second one sees that something is different.
    assert sorted(await asyncio.gather(give(500_000), give(500_000))) == ["ConflictError", "ok"]
    assert await give(400_000) == "ok"

    async def lost(transaction_id: str, amount: int) -> Any:
        await world.really(transaction_id, amount)
        raise GatewayUnavailable

    world.on("refund", lost)
    await world.run(timedelta(seconds=5))
    async with sessions() as s:
        found = (await s.execute(select(PaymentRefund.status).order_by(PaymentRefund.id))).scalars()
        assert list(found) == ["sending", "due"]  # the second waits: its total isn't clear yet
    world.on("refund", world.really)
    await world.run(ASK_AGAIN)
    assert await world.went_back() == 200_000
    async with sessions() as s:
        assert set((await s.execute(select(PaymentRefund.status))).scalars()) == {"done"}


async def test_an_error_of_our_own_is_told_after_some_tries(world: Refunding) -> None:
    async def broken(_: str) -> Any:
        raise ValueError("not a number")

    world.on("get_transaction", broken)
    refund = await world.run()
    assert (refund.status, refund.problem, refund.tries) == ("due", "error", 1)
    for _ in range(MAX_TRIES - 1):
        refund = await world.run(ASK_AGAIN)
    assert (refund.status, world.sent) == ("needs_attention", 0)
    assert [subject for _, subject, _ in world.pay.alerts] == ["A refund needs your attention"]


async def test_after_no_answer_an_admin_waits_too(world: Refunding) -> None:
    """The refund may be under way at the gateway without showing in its total yet."""

    async def silent(*_: Any) -> Any:
        raise GatewayUnavailable

    good: Any = world.pay.gateway.refund
    world.on("refund", silent)
    await world.run()
    for _ in range(MAX_TRIES - 1):
        refund = await world.run(ASK_AGAIN)
    assert (refund.status, refund.problem) == ("needs_attention", "no_answer")
    world.on("refund", good)
    async with world.sessions() as s:
        admin = await make_user(s, role=UserRole.admin)
        await s.commit()
        refund_id, admin_id = refund.id, admin.id
        with pytest.raises(AppError) as caught:
            await finish_by_hand(s, world.pay.context, refund_id, admin_id)
        assert caught.value.code == "REFUND_MAY_ARRIVE"
        await s.rollback()
        await retry_refund(s, world.pay.context, refund_id, admin_id)
    assert (await world.run(ASK_AGAIN - timedelta(seconds=1))).status == "due"
    assert (await world.run(timedelta(seconds=1))).status == "done"
    assert (world.sent, await world.went_back()) == (1, 500_000)


async def test_a_second_payment_goes_back_only_if_the_first_is_there(sessions: Sessions) -> None:
    world = Refunding(sessions)
    await World.setup(world)
    await world.start()
    paid = world.pay.pay()
    # Marked paid with a transaction that the gateway doesn't know, and then told the real one.
    assert await world.tell(replace(paid, id="1")) == "paid"
    assert await world.tell(paid) == "paid_twice"
    world.now = utc_now()
    refund = await world.run()
    assert (refund.status, refund.problem) == ("needs_attention", "not_twice")
    assert (await world.pay.gateway.get_transaction(paid.id)).refunded_minor == 0
    assert [subject for _, subject, _ in world.pay.alerts] == ["A refund needs your attention"]


@pytest.mark.parametrize(
    "changes", [{"success": False}, {"order_id": "another"}, {"child": True}, {"id": "another"}]
)
async def test_a_second_payment_stays_if_the_first_was_none(
    sessions: Sessions, changes: dict[str, Any]
) -> None:
    """The gateway knows the first transaction, but it isn't a payment of this order."""
    world = Refunding(sessions)
    await World.setup(world)
    await world.start()
    first = world.pay.pay()
    assert await world.tell(first) == "paid"
    second = world.pay.pay()
    assert await world.tell(second) == "paid_twice"
    good: Any = world.pay.gateway.get_transaction

    async def look(transaction_id: str) -> GatewayTransaction:
        found: GatewayTransaction = await good(transaction_id)
        return replace(found, **changes) if transaction_id == first.id else found

    world.on("get_transaction", look)
    world.now = utc_now()
    refund = await world.run()
    assert (refund.status, refund.problem) == ("needs_attention", "not_twice")
    assert (await good(second.id)).refunded_minor == 0


async def test_somebody_closes_it_just_before_it_is_sent(world: Refunding) -> None:
    good: Any = world.pay.gateway.get_transaction

    async def look(transaction_id: str) -> GatewayTransaction:
        found: GatewayTransaction = await good(transaction_id)
        async with world.sessions() as s, s.begin():
            await s.execute(update(PaymentRefund).values(status="closed"))
        return found

    world.on("get_transaction", look)
    assert (await world.run()).status == "closed"
    assert world.sent == 0
