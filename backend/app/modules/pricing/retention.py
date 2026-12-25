"""End suggestions nobody answered, and delete old ones."""

from datetime import datetime, timedelta

from sqlalchemy import delete, select, update

from app.core.worker import Sessions
from app.modules.pricing.models import PriceSuggestion, SuggestionStatus

KEEP = timedelta(days=761)  # 25 months, like the detailed totals of the analytics
BATCH = 1000

P = PriceSuggestion


async def clean_up_suggestions(sessions: Sessions, now: datetime, batch: int = BATCH) -> int:
    """How many ended or went. Rows that somebody holds have their turn in the next run, so this
    never waits for a provider, and they never wait long for this."""
    ended = select(P.id).where(P.status == SuggestionStatus.open, P.expires_at <= now)
    old = select(P.id).where(P.created_at < now - KEEP)
    done = 0
    async with sessions() as session:
        for found, change in (
            (ended, update(P).values(status=SuggestionStatus.expired)),
            (old, delete(P)),
        ):
            async with session.begin():
                rows = found.order_by(P.id).limit(batch).with_for_update(skip_locked=True)
                if ids := (await session.scalars(rows)).all():
                    await session.execute(
                        change.where(P.id.in_(ids)).execution_options(synchronize_session=False)
                    )
                done += len(ids)
    return done
