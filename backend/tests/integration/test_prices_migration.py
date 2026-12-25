"""Migration 0033: prices per date, the "from" price and the log of price changes."""

from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.modules.tours.models import PriceChange, Tour, TourDate, TourStatus
from tests.factories import make_provider, make_tour, make_tour_date
from tests.integration.test_audit_migration import _migrate

Sessions = async_sessionmaker[AsyncSession]


async def test_every_tour_gets_its_price_as_the_from_price(
    engine: AsyncEngine, sessions: Sessions
) -> None:
    async with sessions() as s:
        provider = await make_provider(s)
        live = await make_tour(
            s, provider, status=TourStatus.published, from_price=Decimal(40), with_image=False
        )
        empty = await make_tour(s, provider, price_per_person=None, with_image=False)
        await make_tour_date(s, live, price_per_person=Decimal(40))
        await s.commit()
        changed = live.updated_at
    try:
        await _migrate(engine, "downgrade", "0032")
        async with engine.connect() as conn:
            assert await conn.scalar(text("SELECT to_regclass('price_changes')")) is None
        await _migrate(engine, "upgrade", "head")
        async with sessions() as s:
            tours = {t.id: t for t in await s.scalars(select(Tour))}
            assert (tours[live.id].from_price, tours[empty.id].from_price) == (Decimal(50), None)
            assert tours[live.id].updated_at == changed
            assert (await s.scalars(select(TourDate.price_per_person))).all() == [None]
    finally:
        await _migrate(engine, "upgrade", "head")


async def test_a_change_of_a_date_belongs_to_its_tour(db_session: AsyncSession) -> None:
    provider = await make_provider(db_session)
    tour = await make_tour(db_session, provider, with_image=False)
    other = await make_tour(db_session, provider, with_image=False)
    date = await make_tour_date(db_session, tour)
    db_session.add(PriceChange(tour_id=other.id, tour_date_id=date.id, new_price=Decimal(5)))
    with pytest.raises(IntegrityError, match="fk_price_changes_date_of_tour"):
        await db_session.flush()
