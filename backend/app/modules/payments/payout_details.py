"""The bank account a payee is paid to: changing it, and looking at it."""

import uuid
from datetime import datetime, timedelta

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.core.errors import NotFoundError
from app.modules.payments.context import PaymentsContext
from app.modules.payments.models import PayoutDetails
from app.modules.payments.vault import BankAccount, Unreadable, unavailable

log = structlog.get_logger()

# Nothing is paid out this long after a change. Whoever got into the account can't have the money
# sent to themselves before the owner has read the email about it.
PAUSE = timedelta(days=3)


def paused_until(details: PayoutDetails, now: datetime) -> datetime | None:
    until = details.changed_at + PAUSE
    return until if now < until else None


async def details_of(session: AsyncSession, payee_id: uuid.UUID) -> PayoutDetails | None:
    return await session.get(PayoutDetails, payee_id, populate_existing=True)


async def save_details(
    session: AsyncSession,
    ctx: PaymentsContext,
    payee_id: uuid.UUID,
    account: BankAccount,
    actor_id: uuid.UUID,
) -> None:
    """The host holds the payee's own lock, so two changes can't cross. Commits. The same account
    again changes nothing, and pauses nothing."""
    secret = ctx.vault.seal(payee_id, account)
    details = await details_of(session, payee_id)
    if details is not None:
        try:
            if ctx.vault.open(payee_id, details.secret) == account:
                details.secret = secret  # with the newest key
                await session.commit()
                return
        except Unreadable:  # from a key that is gone: replaced now
            pass
    now, last4 = ctx.clock(), account.iban[-4:]
    if details is None:
        details = PayoutDetails(payee_id=payee_id)
        session.add(details)
    details.secret, details.last4, details.changed_at = secret, last4, now
    await _audit(session, ctx, payee_id, "changed", actor_id)
    await ctx.payables.payout_details_changed(session, payee_id, last4, now + PAUSE)
    await session.commit()


async def reveal_details(
    session: AsyncSession, ctx: PaymentsContext, payee_id: uuid.UUID, admin_id: uuid.UUID
) -> BankAccount:
    """For the admin who sends the money. Who looked is in the audit log before they see it."""
    details = await details_of(session, payee_id)
    if details is None:
        raise NotFoundError("There are no bank details yet.")
    try:
        account = ctx.vault.open(payee_id, details.secret)
    except Unreadable as exc:
        log.error("payout_details_unreadable", payee_id=str(payee_id))
        raise unavailable() from exc
    await _audit(session, ctx, payee_id, "viewed", admin_id)
    await session.commit()
    return account


async def _audit(
    session: AsyncSession, ctx: PaymentsContext, payee_id: uuid.UUID, what: str, actor: uuid.UUID
) -> None:
    await ctx.audit(
        session,
        AuditEntry(
            actor_id=actor,
            action=f"payout_details.{what}",
            entity_type=ctx.payee_type,
            entity_id=payee_id,
        ),
    )
