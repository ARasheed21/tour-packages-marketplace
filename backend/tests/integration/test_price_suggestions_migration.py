"""Migration 0034: price suggestions, down and up again on a database with price changes."""

from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.modules.tours.models import PriceChange, TourStatus
from tests.factories import make_provider, make_tour, make_tour_date
from tests.integration.test_audit_migration import _migrate


async def test_the_price_log_survives_both_directions(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with sessions() as s:
        tour = await make_tour(
            s, await make_provider(s), status=TourStatus.published, with_image=False
        )
        date = await make_tour_date(s, tour)
        s.add(PriceChange(tour_id=tour.id, tour_date_id=date.id, new_price=Decimal(60)))
        await s.commit()
    try:
        await _migrate(engine, "downgrade", "0033")
        async with engine.connect() as conn:
            for table in ("price_suggestions", "price_lowest"):
                assert await conn.scalar(text(f"SELECT to_regclass('{table}')")) is None
        await _migrate(engine, "upgrade", "head")
        async with sessions() as s:
            (change,) = await s.scalars(select(PriceChange))
            assert (change.new_price, change.suggestion_id) == (60, None)
    finally:
        await _migrate(engine, "upgrade", "head")
