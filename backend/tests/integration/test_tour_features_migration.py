"""Migration 0035: tour features, down and up again on a database with tours."""

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.modules.tours.models import Tour, TourFeature
from tests.factories import make_provider, make_tour
from tests.integration.test_audit_migration import _migrate


async def test_tours_survive_both_directions(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with sessions() as s:
        tour = await make_tour(s, await make_provider(s), with_image=False)
        s.add(TourFeature(tour_id=tour.id, feature="hotel_pickup", offered=True))
        await s.commit()
    try:
        await _migrate(engine, "downgrade", "0034")
        async with engine.connect() as conn:
            assert await conn.scalar(text("SELECT to_regclass('tour_features')")) is None
        await _migrate(engine, "upgrade", "head")
        async with sessions() as s:
            assert await s.get(Tour, tour.id) is not None
            assert await s.scalar(select(func.count()).select_from(TourFeature)) == 0
    finally:
        await _migrate(engine, "upgrade", "head")
