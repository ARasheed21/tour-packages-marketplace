"""The worker step that sends refunds.

The gateway has no key that makes a repeated refund harmless, so nothing is ever sent blindly:
before every try it is asked how much of the transaction went back so far. That has to be what we
know of. If it is more by exactly this refund, the refund has happened, whether its answer was
lost or a person made it in the dashboard. Anything else needs a person.

No row is locked while the gateway is asked. A claimed refund is out of reach of other workers
until `next_try_at`, and one that was sent stays `sending` until the gateway confirms it."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

import structlog
from sqlalchemy import Select, func, select
from sqlalchemy.orm import aliased

from app.contracts.payments import RefundStatus
from app.core.worker import Sessions, Step, StepResult
from app.modules.payments.context import PaymentsContext
from app.modules.payments.models import Payment, PaymentRefund
from app.modules.payments.ports import (
    GatewayRefused,
    GatewayTransaction,
    GatewayUnavailable,
    PaymentGateway,
)
from app.modules.payments.refunds import OPEN, complete, give_up, known_total, lock_refund

log = structlog.get_logger()

R = RefundStatus

CLAIM = timedelta(minutes=5)  # longer than all calls of one try together
# After a try without a clear answer. A refund that is still under way at the gateway must not
# look as if it never happened, so this is much longer than any answer takes.
ASK_AGAIN = timedelta(minutes=30)
REFUSED_AGAIN = timedelta(days=1)  # such as a balance that is too low today
MAX_TRIES = 5
PATIENCE = timedelta(days=5)  # with a gateway that doesn't even say what went back


@dataclass(frozen=True)
class _Claimed:
    id: uuid.UUID
    transaction_id: str
    amount: int
    created_at: datetime
    gateway_refund_id: str | None
    known: int  # what went back of the transaction, as far as we know


class RefundStep(Step):
    name = "refunds"

    def __init__(self, context: Callable[[], PaymentsContext]) -> None:
        self._context = context

    async def run(self, sessions: Sessions) -> StepResult:
        ctx = self._context()
        if not ctx.on:  # they wait until payments are on again
            return StepResult(done=0, next_due=None)
        claimed = await self._claim(sessions, ctx)
        if claimed is not None:
            try:
                outcome = await self._try(sessions, ctx, claimed)
            except Exception as exc:  # the claim runs out, and then it is asked about first
                log.error("refund_failed", refund_id=str(claimed.id), exc_info=exc)
                outcome = "error"
            ctx.count("refund", outcome)
            log.info("refund_result", refund_id=str(claimed.id), outcome=outcome)
        async with sessions() as session, session.begin():
            soonest = _open(ctx).with_only_columns(func.min(PaymentRefund.next_try_at))
            next_due = (await session.execute(soonest)).scalar_one()
        return StepResult(done=int(claimed is not None), next_due=next_due)

    async def _claim(self, sessions: Sessions, ctx: PaymentsContext) -> _Claimed | None:
        now = ctx.clock()
        async with sessions() as session, session.begin():
            stmt = (
                _open(ctx)
                .where(PaymentRefund.next_try_at <= now)
                .order_by(PaymentRefund.next_try_at, PaymentRefund.id)
                .limit(1)
                .with_for_update(of=PaymentRefund, skip_locked=True)
            )
            refund = (await session.execute(stmt)).scalar_one_or_none()
            if refund is None:
                return None
            refund.next_try_at = now + CLAIM
            return _Claimed(
                id=refund.id,
                transaction_id=refund.transaction_id,
                amount=refund.amount_minor,
                created_at=refund.created_at,
                gateway_refund_id=refund.gateway_refund_id,
                known=await known_total(session, refund),
            )

    async def _try(self, sessions: Sessions, ctx: PaymentsContext, item: _Claimed) -> str:
        assert ctx.gateway is not None
        state = await self._look(ctx, ctx.gateway, item)
        if state == "not_sent":
            if not await self._mark_sending(sessions, ctx, item):
                return "stale"
            try:
                answer = await ctx.gateway.refund(item.transaction_id, item.amount)
            except GatewayUnavailable:
                state = "no_answer"
            except GatewayRefused as exc:
                state = f"refused_{exc.status}"
            else:
                state = await self._answered(sessions, ctx, ctx.gateway, item, answer)
        return await self._save(sessions, ctx, item, state)

    async def _look(self, ctx: PaymentsContext, gateway: PaymentGateway, item: _Claimed) -> str:
        """Where the refund stands, by the gateway's own word: not_sent, done, waiting,
        unexpected_total, unclear or refused."""
        try:
            total = (await gateway.get_transaction(item.transaction_id)).refunded_minor
            if total == item.known + item.amount:
                return "done"
            if total != item.known:
                return "unexpected_total"
            if item.gateway_refund_id is None:
                return "not_sent"
            # It was answered, but isn't counted yet: never send it again before that is clear.
            state = _outcome(await gateway.get_transaction(item.gateway_refund_id), item)
        except (GatewayUnavailable, GatewayRefused):
            state = "waiting"
        late = ctx.clock() - item.created_at > PATIENCE
        return "unclear" if state == "waiting" and late else state

    async def _answered(
        self,
        sessions: Sessions,
        ctx: PaymentsContext,
        gateway: PaymentGateway,
        item: _Claimed,
        answer: GatewayTransaction,
    ) -> str:
        outcome = _outcome(answer, item)
        if outcome.startswith("refused"):
            return outcome
        async with sessions() as session, session.begin():
            found = await lock_refund(session, item.id)
            assert found is not None
            found[1].gateway_refund_id = answer.id
        # An answer alone doesn't prove it: the payment itself has to show it too.
        return await self._look(ctx, gateway, replace(item, gateway_refund_id=answer.id))

    async def _mark_sending(self, sessions: Sessions, ctx: PaymentsContext, item: _Claimed) -> bool:
        """Before it is sent, so that a crash looks like a lost answer. False: somebody else moved
        it meanwhile, or something else went back."""
        async with sessions() as session, session.begin():
            found = await lock_refund(session, item.id)
            if found is None:
                return False
            refund = found[1]
            if (
                refund.status not in (R.due, R.sending)
                or refund.amount_minor != item.amount
                or await known_total(session, refund) != item.known
            ):
                return False
            refund.status = R.sending.value
            refund.tries += 1
            refund.next_try_at = ctx.clock() + ASK_AGAIN
            return True

    async def _save(
        self, sessions: Sessions, ctx: PaymentsContext, item: _Claimed, state: str
    ) -> str:
        now = ctx.clock()
        alert = None
        async with sessions() as session, session.begin():
            found = await lock_refund(session, item.id)
            if found is None or found[1].status not in (R.due, R.sending):
                return "stale"
            payment, refund = found
            if state == "done":
                await complete(session, ctx, payment, refund)
                return state
            refund.problem = state
            if state.startswith("refused"):  # a clear no: nothing happened
                refund.status, refund.gateway_refund_id = R.due.value, None
                refund.next_try_at = now + REFUSED_AGAIN
            else:
                refund.next_try_at = now + ASK_AGAIN
            tried_enough = refund.tries >= MAX_TRIES and state != "waiting"
            if state in ("unexpected_total", "unclear") or tried_enough:
                give_up(payment, refund, state)
                alert = _gave_up(payment, state)
            elif state.startswith("refused") and refund.tries == 1:
                alert = _refused(payment, state)
        if alert is not None:
            await ctx.alert(f"refund_{item.id}_{alert[0]}", *alert[1:])
        return state


def _open(ctx: PaymentsContext) -> Select[PaymentRefund]:
    """What the worker may handle: of each transaction only the oldest that isn't over, because
    the totals of two at once couldn't be told apart."""
    assert ctx.gateway is not None and ctx.mode is not None
    older = aliased(PaymentRefund)
    return (
        select(PaymentRefund)
        .join(Payment, Payment.id == PaymentRefund.payment_id)
        .where(
            PaymentRefund.status.in_((R.due.value, R.sending.value)),
            PaymentRefund.gateway == ctx.gateway.name,
            Payment.mode == ctx.mode.value,
            ~select(older.id)
            .where(
                older.gateway == PaymentRefund.gateway,
                older.transaction_id == PaymentRefund.transaction_id,
                older.status.in_([status.value for status in OPEN]),
                older.id < PaymentRefund.id,
            )
            .exists(),
        )
    )


def _outcome(refund: GatewayTransaction, item: _Claimed) -> str:
    """What the refund's own transaction says."""
    if refund.pending:
        return "waiting"
    if not refund.success:
        return "refused"
    return "done" if refund.amount_minor == item.amount else "unexpected_total"


def _gave_up(payment: Payment, state: str) -> tuple[str, str, str]:
    why = {
        "unexpected_total": "The payment company says that another amount went back than we know "
        "of. Perhaps somebody refunded it in the dashboard.",
        "unclear": "The payment company didn't say for days what went back.",
    }.get(state, f"It was tried {MAX_TRIES} times. The last result: {state}.")
    return (
        "stuck",
        "A refund needs your attention",
        f"A refund for the {payment.reference_type} {payment.reference_id} is not tried any more. "
        f"{why} Open the {payment.reference_type} in the admin area to decide.",
    )


def _refused(payment: Payment, state: str) -> tuple[str, str, str]:
    return (
        "refused",
        "The payment company refused a refund",
        f"The refund for the {payment.reference_type} {payment.reference_id} was refused "
        f"({state}). Often the balance there is too low. It is tried again once a day, "
        f"{MAX_TRIES} times in all, so you don't have to do anything if the balance is filled up.",
    )
