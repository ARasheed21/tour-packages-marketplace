"""Keep the log small, and personal data no longer than needed (A§8.4).

A limited number of rows per step and run: the tick's time is short, and the next one goes on.
"""

from datetime import datetime, timedelta

from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.modules.audit.models import AuditChain, AuditEvent

# Signing in is what people do most, and the least worth keeping.
SESSION_ACTIONS = ("user.logged_in", "user.password_reset")

LIMIT = 1000

E = AuditEvent


async def purge(
    sessions: async_sessionmaker[AsyncSession], now: datetime, limit: int = LIMIT
) -> dict[str, int]:
    """How many rows each step changed. Only sealed entries are deleted, apart from session
    actions, which are never sealed."""
    settings = get_settings()

    def before(days: int) -> datetime:
        return now - timedelta(days=days)

    wiped = update(E).values(ip_address=None, user_agent=None)
    steps = (
        # The address and browser are not part of the chain's hash.
        (
            "audit_ip_wiped",
            (E.created_at < before(settings.audit_ip_retention_days), E.ip_address.is_not(None)),
            wiped,
        ),
        # Session actions stay out of the chain, so their holes don't break it.
        (
            "audit_sessions_deleted",
            (
                E.created_at < before(settings.audit_session_retention_days),
                E.action.in_(SESSION_ACTIONS),
            ),
            delete(E),
        ),
    )
    done: dict[str, int] = {}
    async with sessions() as session, session.begin():
        # Taken first, as the seal job does: two runs at once wait for each other on the chain.
        chain = (
            await session.scalars(
                select(AuditChain)
                .where(AuditChain.id == 1)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).one()
        # The table is append-only for everything else. This ends with the transaction.
        await session.execute(text("SET LOCAL audit.maintenance = 'on'"))
        for name, old, change in steps:
            # Read first: as a subquery of the change, PostgreSQL may run it again for every
            # row, and each run would take the next rows, past the limit.
            stmt = select(E.id).where(*old).order_by(E.created_at).limit(limit)
            ids = (await session.scalars(stmt.with_for_update(skip_locked=True))).all()
            if ids:
                await session.execute(
                    change.where(E.id.in_(ids)).execution_options(synchronize_session=False)
                )
            done[name] = len(ids)
        done["audit_deleted"] = await _delete_old(
            session, chain, before(settings.audit_retention_days), limit
        )
    return done


async def _delete_old(
    session: AsyncSession, chain: AuditChain, cutoff: datetime, limit: int
) -> int:
    """The oldest sealed entries, in chain order and only from its start, so that no older entry
    is left behind the anchor. The anchor moves to the last one deleted, and the chain is
    checked from there."""
    oldest = (
        await session.execute(
            select(E.id, E.seq, E.hash, E.created_at)
            .where(E.seq <= chain.head_seq)
            .order_by(E.seq)
            .limit(limit)
        )
    ).all()
    gone = []
    for row in oldest:
        if row.created_at >= cutoff:
            break
        gone.append(row.id)
        chain.anchor_seq = row.seq
        if row.hash is not None:
            chain.anchor_hash = row.hash
    if gone:
        await session.execute(
            delete(E).where(E.id.in_(gone)).execution_options(synchronize_session=False)
        )
    return len(gone)
