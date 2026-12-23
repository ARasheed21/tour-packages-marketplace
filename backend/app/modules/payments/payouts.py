"""Sending payees their money, one numbered receipt for each transfer.

    draft ──issue──> issued ──> confirmed
      │                │ ^──solved── problem
      └────cancel──────┴──────────────┘

A person makes the transfer at the bank. The system says what is ready, keeps it from being paid
twice, and writes down what was sent.

Locks: the payee's row first (ctx.payees.lock), then the payout, then the payments of its lines in
the order of their ids, then the counter. Whoever changes an earning holds its payment, so nothing
moves between the last look and the receipt. Nothing here commits: the host may add to it."""

import asyncio
import uuid
from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

import structlog
from sqlalchemy import Select, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.audit import AuditEntry
from app.contracts.payments import EarningState, Money, PaymentMode, PayoutStatus
from app.core.db import count_rows
from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.modules.payments.balance import LEFT, WAS_PAID, Scope, mode_of, paid_so_far, scope_of
from app.modules.payments.context import PaymentsContext
from app.modules.payments.models import (
    Account,
    AttemptStatus,
    LedgerTransfer,
    Payment,
    PaymentAttempt,
    PaymentEarning,
    Payout,
    PayoutCounter,
    PayoutDetails,
    PayoutLine,
)
from app.modules.payments.payout_details import details_of, paused_until
from app.modules.payments.ports import (
    GatewayRefused,
    GatewayUnavailable,
    PayoutNews,
    PayoutNotice,
    Sold,
)

log = structlog.get_logger()

Sessions = async_sessionmaker[AsyncSession]
S = PayoutStatus

# Every line locks a payment, and a receipt has to stay readable. The rest is for the next payout.
MAX_LINES = 200
# A draft holds bookings back from other payouts, so somebody should finish or cancel it.
STALE_AFTER = timedelta(days=7)
REMIND_AFTER = timedelta(days=7)
REMINDER_BATCH = 100
# It is already tomorrow in some places. And a wrong year can't be corrected afterwards.
AHEAD = timedelta(hours=14)
LONGEST_AGO = timedelta(days=60)

NUMBER = {PaymentMode.live: "PO", PaymentMode.test: "TEST-PO"}


# --- what is ready ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ReadyPayee:
    payee_id: uuid.UUID
    name: str
    total_minor: int  # not above zero: refunds took more than what is ready
    lines: int


@dataclass(frozen=True)
class ReadyLine:
    earning_id: uuid.UUID
    payment_id: uuid.UUID
    reference_type: str
    reference_id: uuid.UUID
    sold: Sold
    correction: bool
    kept_minor: int
    commission_minor: int
    share_minor: int


def _in_draft() -> Select[uuid.UUID]:
    return (
        select(PayoutLine.earning_id)
        .join(Payout, Payout.id == PayoutLine.payout_id)
        .where(Payout.status == S.draft.value)
    )


async def list_ready(session: AsyncSession, ctx: PaymentsContext) -> list[ReadyPayee]:
    """Everybody who can be paid now, the most money first."""
    mode = ctx.mode or await _latest_mode(session)
    if mode is None:
        return []
    scope = await scope_of(session, ctx, mode)
    stmt = (
        select(PaymentEarning.payee_id, func.sum(LEFT), func.count())
        .join(Payment, Payment.id == PaymentEarning.payment_id)
        .where(
            *scope.where,
            LEFT != 0,
            scope.state == EarningState.ready.value,
            PaymentEarning.id.not_in(_in_draft()),
        )
        .group_by(PaymentEarning.payee_id)
    )
    rows = (await session.execute(stmt)).all()
    payees = await ctx.payees.find(session, [row[0] for row in rows])
    found = [
        ReadyPayee(payee_id, payees[payee_id].name, int(total), count)
        for payee_id, total, count in rows
        if payee_id in payees and not payees[payee_id].frozen
    ]
    return sorted(found, key=lambda payee: (-payee.total_minor, payee.name))


async def _latest_mode(session: AsyncSession) -> PaymentMode | None:
    stmt = select(Payment.mode).order_by(Payment.id.desc()).limit(1)
    found = (await session.execute(stmt)).scalar_one_or_none()
    return PaymentMode(found) if found else None


async def ready_lines(
    session: AsyncSession, ctx: PaymentsContext, payee_id: uuid.UUID
) -> list[ReadyLine]:
    """What a payout to this payee can have, at most MAX_LINES: corrections first, then what has
    been ready for longest."""
    mode = await mode_of(session, ctx, payee_id)
    if mode is None:
        return []
    return await _ready(session, ctx, await _scope(session, ctx, mode, payee_id))


async def _scope(
    session: AsyncSession, ctx: PaymentsContext, mode: PaymentMode, payee_id: uuid.UUID
) -> Scope:
    frozen = await ctx.payables.frozen(session, payee_id)
    return await scope_of(session, ctx, mode, payee_id, frozen=frozen)


async def _ready(
    session: AsyncSession,
    ctx: PaymentsContext,
    scope: Scope,
    only: Collection[uuid.UUID] | None = None,
) -> list[ReadyLine]:
    """only: these, and what is below zero. That is never left out."""
    kept = PaymentEarning.kept_minor - paid_so_far(PayoutLine.kept_minor)
    commission = PaymentEarning.commission_minor - paid_so_far(PayoutLine.commission_minor)
    stmt = (
        select(
            PaymentEarning.id,
            PaymentEarning.payment_id,
            Payment.reference_type,
            Payment.reference_id,
            WAS_PAID,
            kept,
            commission,
            LEFT,
        )
        .join(Payment, Payment.id == PaymentEarning.payment_id)
        .where(
            *scope.where,
            LEFT != 0,
            scope.state == EarningState.ready.value,
            PaymentEarning.id.not_in(_in_draft()),
        )
        .order_by(LEFT >= 0, PaymentEarning.ready_at, PaymentEarning.id)
        .limit(MAX_LINES)
    )
    if only is not None:
        stmt = stmt.where(or_(PaymentEarning.id.in_(only), LEFT < 0))
    rows = (await session.execute(stmt)).all()
    ids: dict[str, list[uuid.UUID]] = defaultdict(list)
    for row in rows:
        ids[row.reference_type].append(row.reference_id)
    sold = {
        (kind, reference_id): facts
        for kind, references in ids.items()
        for reference_id, facts in (await ctx.payees.sold(session, kind, references)).items()
    }
    return [
        ReadyLine(
            earning_id=earning_id,
            payment_id=payment_id,
            reference_type=kind,
            reference_id=reference_id,
            sold=sold[kind, reference_id],
            correction=was_paid,
            kept_minor=kept_minor,
            commission_minor=commission_minor,
            share_minor=left,
        )
        for (
            earning_id, payment_id, kind, reference_id,
            was_paid, kept_minor, commission_minor, left,
        ) in rows
    ]  # fmt: skip


# --- a draft ---------------------------------------------------------------------------------


async def prepare(
    session: AsyncSession,
    ctx: PaymentsContext,
    payee_id: uuid.UUID,
    only: Collection[uuid.UUID] | None,
    admin_id: uuid.UUID,
) -> Payout:
    """Reserve what is ready, or only the chosen earnings, for one transfer."""
    if not await ctx.payees.lock(session, payee_id):
        raise NotFoundError("Provider not found.")
    mode = await mode_of(session, ctx, payee_id)
    if mode is None:
        raise _nothing_ready()
    lines = await _ready(session, ctx, await _scope(session, ctx, mode, payee_id), only)
    if only is not None and not set(only) <= {line.earning_id for line in lines}:
        raise ConflictError(
            "PAYOUT_CHANGED", "Some of these bookings aren't ready any more. Look at them again."
        )
    payout = Payout(
        payee_id=payee_id,
        mode=mode.value,
        currency=ctx.charge_currency,
        status=S.draft.value,
        payer_name=ctx.business_name,
        payee_name="",
        prepared_by=admin_id,
    )
    await _fill(session, ctx, payout, lines)
    await _audit(session, ctx, payout, "prepared", admin_id)
    return payout


async def refresh(
    session: AsyncSession, ctx: PaymentsContext, payout_id: uuid.UUID, admin_id: uuid.UUID
) -> Payout:
    """Bring a draft up to date: what isn't ready any more leaves it, and amounts are today's."""
    payout = await _lock(session, ctx, payout_id)
    _must_be(payout, S.draft)
    chosen = {line.earning_id for line in await lines_of(session, payout.id)}
    await session.execute(delete(PayoutLine).where(PayoutLine.payout_id == payout.id))
    scope = await _scope(session, ctx, PaymentMode(payout.mode), payout.payee_id)
    await _fill(session, ctx, payout, await _ready(session, ctx, scope, chosen))
    await _audit(session, ctx, payout, "refreshed", admin_id)
    return payout


async def _fill(
    session: AsyncSession, ctx: PaymentsContext, payout: Payout, lines: Sequence[ReadyLine]
) -> None:
    total = sum(line.share_minor for line in lines)
    if total <= 0:
        raise _nothing_ready()
    payout.payee_name = (await ctx.payees.find(session, [payout.payee_id]))[payout.payee_id].name
    account = await _account(session, ctx, payout)
    payout.account_last4 = account.last4 if account else None
    payout.account_changed_at = account.changed_at if account else None
    payout.total_minor = total
    session.add(payout)
    await session.flush()
    before = (
        select(PayoutLine.earning_id, func.max(PayoutLine.nth))
        .where(PayoutLine.earning_id.in_([line.earning_id for line in lines]))
        .group_by(PayoutLine.earning_id)
    )
    nth = {earning_id: last for earning_id, last in await session.execute(before)}
    session.add_all(
        PayoutLine(
            payout_id=payout.id,
            earning_id=line.earning_id,
            payment_id=line.payment_id,
            nth=nth.get(line.earning_id, 0) + 1,
            reference_type=line.reference_type,
            reference_id=line.reference_id,
            title=line.sold.title,
            day=line.sold.day,
            outcome=line.sold.outcome,
            correction=line.correction,
            kept_minor=line.kept_minor,
            commission_minor=line.commission_minor,
            share_minor=line.share_minor,
        )
        for line in lines
    )
    await session.flush()


async def _account(
    session: AsyncSession, ctx: PaymentsContext, payout: Payout
) -> PayoutDetails | None:
    """The account that it goes to. Test payouts send no money, so they need none, and
    wait for none."""
    details = await details_of(session, payout.payee_id)
    if payout.mode == PaymentMode.live:
        if details is None:
            raise ConflictError(
                "PAYOUT_ACCOUNT_NOT_READY", "The provider hasn't given a bank account yet."
            )
        if (until := paused_until(details, ctx.clock())) is not None:
            raise ConflictError(
                "PAYOUT_ACCOUNT_NOT_READY",
                "The bank account is new, so nothing is paid out to it for 3 days.",
                {"paused_until": until.isoformat()},
            )
    return details


def _nothing_ready() -> ConflictError:
    return ConflictError(
        "PAYOUT_NOTHING_READY", "There is nothing to pay out to this provider right now."
    )


@dataclass(frozen=True)
class DraftChange:
    """What is different since the draft was prepared."""

    total_minor: int  # what the same bookings bring now
    lines: int  # how many of them changed
    account: bool  # the money would go to another account


async def change_of(
    session: AsyncSession, ctx: PaymentsContext, payout: Payout
) -> DraftChange | None:
    lines = await lines_of(session, payout.id)
    scope = await _scope(session, ctx, PaymentMode(payout.mode), payout.payee_id)
    stmt = (
        select(
            PaymentEarning.id,
            LEFT,
            PaymentEarning.kept_minor - paid_so_far(PayoutLine.kept_minor),
        )
        .join(Payment, Payment.id == PaymentEarning.payment_id)
        .where(
            *scope.where,
            PaymentEarning.id.in_([line.earning_id for line in lines]),
            scope.state == EarningState.ready.value,
        )
    )
    now = {earning_id: (int(left), int(kept)) for earning_id, left, kept in
           await session.execute(stmt)}  # fmt: skip
    changed = [
        line for line in lines if now.get(line.earning_id) != (line.share_minor, line.kept_minor)
    ]
    details = await details_of(session, payout.payee_id)
    account = (details.changed_at if details else None) != payout.account_changed_at
    if not changed and not account:
        return None
    return DraftChange(sum(left for left, _ in now.values()), len(changed), account)


# --- the receipt -----------------------------------------------------------------------------


async def issue(
    session: AsyncSession,
    ctx: PaymentsContext,
    payout_id: uuid.UUID,
    transfer_date: date,
    bank_reference: str,
    admin_id: uuid.UUID,
    *,
    already_sent: bool = False,
) -> Payout:
    """The money was sent: make the receipt.

    already_sent: although something changed since the draft, because the bank has the transfer
    already. The receipt says what was sent, and the next payout corrects the difference."""
    now = ctx.clock()
    if not (now - LONGEST_AGO).date() <= transfer_date <= (now + AHEAD).date():
        raise UnprocessableError(
            "TRANSFER_DATE_INVALID",
            f"The transfer can't be in the future, or more than {LONGEST_AGO.days} days ago.",
        )
    payout = await _lock(session, ctx, payout_id)
    _must_be(payout, S.draft)
    lines = await lines_of(session, payout.id)
    ids = {line.payment_id for line in lines}
    await session.execute(
        select(Payment.id).where(Payment.id.in_(ids)).order_by(Payment.id).with_for_update()
    )
    if not already_sent:
        change = await change_of(session, ctx, payout)
        if change is not None:
            raise ConflictError(
                "PAYOUT_CHANGED",
                "Something changed since this payout was prepared.",
                {"total": _text(payout.total_minor), "total_now": _text(change.total_minor)},
            )
        await _account(session, ctx, payout)
    payout.number = await _next_number(session, PaymentMode(payout.mode), now.year)
    payout.status = S.issued.value
    payout.issued_at, payout.issued_by = now, admin_id
    payout.transfer_date, payout.bank_reference = transfer_date, bank_reference
    _post(session, payout, lines, back=False)
    await session.flush()
    await _audit(session, ctx, payout, "issued", admin_id)
    await _tell(session, ctx, payout, "issued", admin_id)
    return payout


async def _next_number(session: AsyncSession, mode: PaymentMode, year: int) -> str:
    stmt = (
        insert(PayoutCounter)
        .values(mode=mode.value, year=year, last=1)
        .on_conflict_do_update(
            index_elements=["mode", "year"], set_={"last": PayoutCounter.last + 1}
        )
        .returning(PayoutCounter.last)
    )
    last = (await session.execute(stmt)).scalar_one()
    return f"{NUMBER[mode]}-{year}-{last:04d}"


def _post(
    session: AsyncSession, payout: Payout, lines: Sequence[PayoutLine], *, back: bool
) -> None:
    """A transfer for each line. One below zero goes the other way, and so does a cancellation."""
    for line in lines:
        forward = (line.share_minor > 0) != back
        source, to = (
            (Account.payee, Account.paid_out) if forward else (Account.paid_out, Account.payee)
        )
        session.add(
            LedgerTransfer(
                key=f"payout_line:{line.id}{':cancelled' if back else ''}",
                payment_id=line.payment_id,
                payee_id=payout.payee_id,
                mode=payout.mode,
                from_account=source.value,
                to_account=to.value,
                amount_minor=abs(line.share_minor),
                currency=payout.currency,
                reason="payout_cancelled" if back else "paid_out",
            )
        )


async def cancel(
    session: AsyncSession,
    ctx: PaymentsContext,
    payout_id: uuid.UUID,
    reason: str | None,
    admin_id: uuid.UUID,
) -> Payout:
    """It didn't happen, or it was wrong: its bookings are ready again. A receipt keeps its number
    and stays readable. One that the payee confirmed can't be cancelled."""
    payout = await _lock(session, ctx, payout_id)
    _must_be(payout, S.draft, S.issued, S.problem)
    sent = payout.status != S.draft
    if sent and not reason:
        raise UnprocessableError(
            "PAYOUT_REASON_REQUIRED", "Write why this receipt is cancelled. The provider reads it."
        )
    payout.status = S.cancelled.value
    payout.cancelled_at, payout.cancelled_by = ctx.clock(), admin_id
    payout.cancel_reason = reason
    if sent:
        _post(session, payout, await lines_of(session, payout.id), back=True)
    await session.flush()
    await _audit(session, ctx, payout, "cancelled", admin_id)
    if sent:
        await _tell(session, ctx, payout, "cancelled", admin_id, reason)
    return payout


# --- the payee's answer ----------------------------------------------------------------------


async def confirm(
    session: AsyncSession,
    ctx: PaymentsContext,
    payout_id: uuid.UUID,
    payee_id: uuid.UUID,
    actor_id: uuid.UUID,
) -> Payout:
    """The money arrived, maybe after a problem was reported. Again changes nothing."""
    payout = await _own(session, payout_id, payee_id)
    if payout.status == S.confirmed:
        return payout
    _must_be(payout, S.issued, S.problem)
    payout.status, payout.answered_at = S.confirmed.value, ctx.clock()
    await session.flush()
    await _audit(session, ctx, payout, "confirmed", actor_id)
    return payout


async def report_problem(
    session: AsyncSession,
    ctx: PaymentsContext,
    payout_id: uuid.UUID,
    payee_id: uuid.UUID,
    note: str,
    actor_id: uuid.UUID,
) -> Payout:
    payout = await _own(session, payout_id, payee_id)
    _must_be(payout, S.issued)
    payout.status, payout.answered_at = S.problem.value, ctx.clock()
    payout.problem_note = note
    payout.solved_at = payout.solved_by = payout.solved_note = None
    await session.flush()
    await _audit(session, ctx, payout, "problem_reported", actor_id)
    await _tell(session, ctx, payout, "problem", actor_id)
    return payout


async def solve(
    session: AsyncSession,
    ctx: PaymentsContext,
    payout_id: uuid.UUID,
    note: str,
    admin_id: uuid.UUID,
) -> Payout:
    """The receipt is right after all. The payee reads why, and can answer again."""
    payout = await _lock(session, ctx, payout_id)
    _must_be(payout, S.problem)
    payout.status = S.issued.value
    payout.solved_at, payout.solved_by, payout.solved_note = ctx.clock(), admin_id, note
    await session.flush()
    await _audit(session, ctx, payout, "problem_solved", admin_id)
    await _tell(session, ctx, payout, "solved", admin_id, note)
    return payout


async def remind(sessions: Sessions, ctx: PaymentsContext) -> int:
    """Ask once about the receipts that nobody has answered for a week."""
    async with sessions() as session, session.begin():
        stmt = (
            select(Payout)
            .where(
                Payout.status == S.issued.value,
                Payout.answered_at.is_(None),
                Payout.reminded_at.is_(None),
                Payout.issued_at <= ctx.clock() - REMIND_AFTER,
            )
            .order_by(Payout.id)
            .limit(REMINDER_BATCH)
            .with_for_update(skip_locked=True)
        )
        payouts = list((await session.execute(stmt)).scalars())
        for payout in payouts:
            payout.reminded_at = ctx.clock()
            await _tell(session, ctx, payout, "unanswered", None)
    return len(payouts)


# --- reading ---------------------------------------------------------------------------------


async def lines_of(session: AsyncSession, payout_id: uuid.UUID) -> list[PayoutLine]:
    """Corrections last, as on the receipt."""
    stmt = (
        select(PayoutLine)
        .where(PayoutLine.payout_id == payout_id)
        .order_by(PayoutLine.share_minor < 0, PayoutLine.id)
    )
    return list((await session.execute(stmt)).scalars())


async def one(
    session: AsyncSession, payout_id: uuid.UUID, payee_id: uuid.UUID | None = None
) -> Payout:
    """payee_id: as this payee sees it. Drafts, and drafts that were cancelled, are ours."""
    payout = await session.get(Payout, payout_id)
    hidden = payout is None or (
        payee_id is not None and (payout.payee_id != payee_id or payout.number is None)
    )
    if payout is None or hidden:
        raise not_found()
    return payout


@dataclass(frozen=True)
class PayoutFilters:
    payee_id: uuid.UUID | None = None
    status: PayoutStatus | None = None
    needs_attention: bool | None = None
    numbered: bool = False  # only what a payee may see


def is_stale(ctx: PaymentsContext, payout: Payout) -> bool:
    return payout.status == S.draft and payout.created_at <= ctx.clock() - STALE_AFTER


async def list_payouts(
    session: AsyncSession,
    ctx: PaymentsContext,
    filters: PayoutFilters,
    limit: int,
    before_id: uuid.UUID | None,
) -> tuple[list[tuple[Payout, int]], int]:
    """Newest first, each with its number of lines. Fetches limit + 1."""
    stmt = select(Payout)
    if filters.payee_id is not None:
        stmt = stmt.where(Payout.payee_id == filters.payee_id)
    if filters.status is not None:
        stmt = stmt.where(Payout.status == filters.status.value)
    if filters.numbered:
        stmt = stmt.where(Payout.number.is_not(None))
    if filters.needs_attention is not None:
        needs = (Payout.status == S.problem.value) | (
            (Payout.status == S.draft.value) & (Payout.created_at <= ctx.clock() - STALE_AFTER)
        )
        stmt = stmt.where(needs if filters.needs_attention else ~needs)
    total = await count_rows(session, stmt)
    if before_id is not None:
        stmt = stmt.where(Payout.id < before_id)
    page = stmt.order_by(Payout.id.desc()).limit(limit + 1)
    payouts = list((await session.execute(page)).scalars())
    counts = (
        select(PayoutLine.payout_id, func.count())
        .where(PayoutLine.payout_id.in_([payout.id for payout in payouts]))
        .group_by(PayoutLine.payout_id)
    )
    lines = {payout_id: count for payout_id, count in await session.execute(counts)}
    return [(payout, lines.get(payout.id, 0)) for payout in payouts], total


@dataclass(frozen=True)
class Settlement:
    """Whether the payment company has passed the money of a payout on to us."""

    settled: int = 0
    not_settled: int = 0
    unknown: int = 0


ASK_AT_ONCE = 4
ASK_SECONDS = 8.0


async def settlement(
    session: AsyncSession, ctx: PaymentsContext, payout_id: uuid.UUID
) -> Settlement:
    """Ask about each payment. What the answer promises isn't documented, so it is only a hint for
    the person who sends the money. Ends the session's transaction."""
    payout = await one(session, payout_id)
    lines = [line for line in await lines_of(session, payout.id) if line.share_minor > 0]
    stmt = select(PaymentAttempt.gateway, PaymentAttempt.gateway_transaction_id).where(
        PaymentAttempt.payment_id.in_([line.payment_id for line in lines]),
        PaymentAttempt.status == AttemptStatus.paid,
    )
    gateway = ctx.gateway
    asked = [
        transaction_id
        for name, transaction_id in await session.execute(stmt)
        if gateway is not None and name == gateway.name and transaction_id is not None
    ]
    await session.commit()  # no connection is held while the gateway answers
    answers: list[bool] = []
    room = asyncio.Semaphore(ASK_AT_ONCE)

    async def ask(transaction_id: str) -> None:
        assert gateway is not None
        async with room:
            try:
                found = await gateway.get_transaction(transaction_id)
            except (GatewayUnavailable, GatewayRefused):
                return
        if found.settled is not None:
            answers.append(found.settled)

    try:
        async with asyncio.timeout(ASK_SECONDS), asyncio.TaskGroup() as tasks:
            for transaction_id in asked:
                tasks.create_task(ask(transaction_id))
    except TimeoutError:
        log.info("settlement_unfinished", payout_id=str(payout_id), asked=len(asked))
    yes = sum(answers)
    return Settlement(yes, len(answers) - yes, max(0, len(lines) - len(answers)))


# --- helpers ---------------------------------------------------------------------------------


def not_found() -> NotFoundError:
    return NotFoundError("Payout not found.")


async def _lock(session: AsyncSession, ctx: PaymentsContext, payout_id: uuid.UUID) -> Payout:
    payout = await session.get(Payout, payout_id)
    if payout is None:
        raise not_found()
    await ctx.payees.lock(session, payout.payee_id)
    return await session.get_one(Payout, payout_id, with_for_update=True, populate_existing=True)


async def _own(session: AsyncSession, payout_id: uuid.UUID, payee_id: uuid.UUID) -> Payout:
    await one(session, payout_id, payee_id)
    return await session.get_one(Payout, payout_id, with_for_update=True, populate_existing=True)


def _must_be(payout: Payout, *allowed: PayoutStatus) -> None:
    if payout.status not in allowed:
        raise ConflictError(
            "INVALID_STATE_TRANSITION",
            f"This isn't possible for a payout that is {payout.status}.",
            {"status": payout.status},
        )


def _text(minor: int) -> str:
    return str(minor * Decimal("0.01"))


async def _audit(
    session: AsyncSession, ctx: PaymentsContext, payout: Payout, what: str, actor_id: uuid.UUID
) -> None:
    """Never what somebody typed."""
    await ctx.audit(
        session,
        AuditEntry(
            actor_id=actor_id,
            action=f"payout.{what}",
            entity_type="payout",
            entity_id=payout.id,
            metadata={
                "payout_number": payout.number,
                "payout_total": _text(payout.total_minor),
                "payout_currency": payout.currency,
            },
        ),
    )


async def _tell(
    session: AsyncSession,
    ctx: PaymentsContext,
    payout: Payout,
    what: PayoutNews,
    actor_id: uuid.UUID | None,
    note: str | None = None,
) -> None:
    assert payout.number is not None and payout.transfer_date is not None
    count = select(func.count()).where(PayoutLine.payout_id == payout.id)
    notice = PayoutNotice(
        payout_id=payout.id,
        payee_id=payout.payee_id,
        number=payout.number,
        total=Money(amount_minor=payout.total_minor, currency=payout.currency),
        lines=(await session.execute(count)).scalar_one(),
        transfer_date=payout.transfer_date,
        account_last4=payout.account_last4,
        mode=PaymentMode(payout.mode),
    )
    await ctx.payees.told(session, what, notice, actor_id, note)
