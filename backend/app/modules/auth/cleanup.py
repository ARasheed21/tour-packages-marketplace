"""Delete sign-ins that ended a while ago. Every refresh adds a token, so without this they
would become the largest table."""

from datetime import datetime, timedelta

from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.auth.models import AuthSession, PasswordResetToken, RefreshToken

# After its end a token can't be used, but until it is gone, using a replaced one again still ends
# the whole session. Longer than the day in which reset codes are counted.
KEEP = timedelta(days=7)
BATCH = 2000  # of each table in one run; the runs of a day cover many thousands of people


async def delete_old_sign_ins(
    sessions: async_sessionmaker[AsyncSession], now: datetime, limit: int = BATCH
) -> int:
    """Returns how many rows went. Rows that somebody holds wait for the next run."""
    before = now - KEEP
    R, S, P = RefreshToken, AuthSession, PasswordResetToken
    # First the tokens, then the sessions that have none left, never the other way round: a token
    # without its session gets a new one when it is used (AuthService._session_of).
    steps = (
        (R.id, select(R.id).where(R.expires_at < before).order_by(R.expires_at)),
        (S.id, select(S.id).where(S.created_at < before, ~exists().where(R.family_id == S.id))),
        (P.id, select(P.id).where(P.expires_at < before)),
    )
    deleted = 0
    for key, stmt in steps:
        async with sessions() as db, db.begin():
            ids = (await db.scalars(stmt.limit(limit).with_for_update(skip_locked=True))).all()
            if ids:
                await db.execute(delete(key.class_).where(key.in_(ids)))
        deleted += len(ids)
    return deleted
