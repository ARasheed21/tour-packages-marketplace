"""Migration 0013: every tour photo becomes a media item of its tour's provider (Review focus 2)."""

from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from uuid6 import uuid7

from tests.factories import make_provider, make_tour
from tests.integration.test_audit_migration import _migrate

Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
async def photos(engine: AsyncEngine, sessions: Sessions) -> AsyncIterator[dict[UUID, UUID]]:
    """Three photos of two providers' tours, as 0012 stored them: image id -> provider's user."""
    async with sessions() as s:
        first, second = await make_provider(s), await make_provider(s)
        tours = [
            (await make_tour(s, first, with_image=False)).id,
            (await make_tour(s, first, with_image=False)).id,
            (await make_tour(s, second, with_image=False)).id,
        ]
        owners = [first.id, first.id, second.id]
        await s.commit()
    await _migrate(engine, "downgrade", "0012")
    made: dict[UUID, UUID] = {}
    try:
        async with engine.begin() as conn:
            for index, (tour_id, owner) in enumerate(zip(tours, owners, strict=True)):
                image_id = uuid7()
                await conn.execute(
                    text(
                        "INSERT INTO tour_images (id, tour_id, storage_key, sort_order)"
                        " VALUES (:id, :tour, :key, 0)"
                    ),
                    {"id": image_id, "tour": tour_id, "key": f"tours/{tour_id}/{index}.webp"},
                )
                made[image_id] = owner
        yield made
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM tour_images"))
        await _migrate(engine, "upgrade", "head")


async def test_each_photo_gets_one_media_item(
    engine: AsyncEngine, photos: dict[UUID, UUID]
) -> None:
    await _migrate(engine, "upgrade", "0013")
    async with engine.begin() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT i.id, i.tour_id, i.storage_key, m.owner_id, m.purpose, m.status,"
                    " m.visibility, m.variants, m.attached_type, m.attached_id, m.expires_at"
                    " FROM tour_images AS i JOIN media AS m ON m.id = i.media_id"
                )
            )
        ).all()
        assert len(rows) == 3
        assert (await conn.execute(text("SELECT count(*) FROM media"))).scalar_one() == 3
        for row in rows:
            assert row.owner_id == photos[row.id]
            assert (row.purpose, row.status, row.visibility) == ("tour_photo", "ready", "public")
            assert row.variants == {"large": {"key": row.storage_key}}
            assert (row.attached_type, row.attached_id) == ("tour", row.tour_id)
            assert row.expires_at is None  # attached: never cleaned up
        # A media item belongs to one photo, and cannot go while the photo uses it.
        with pytest.raises(Exception, match="uq_tour_images_media_id|duplicate"):
            async with conn.begin_nested():
                await conn.execute(
                    text(
                        "UPDATE tour_images"
                        " SET media_id = (SELECT min(media_id::text)::uuid FROM tour_images)"
                    )
                )
        with pytest.raises(Exception, match="fk_tour_images_media_id_media|foreign key"):
            async with conn.begin_nested():
                await conn.execute(text("DELETE FROM media"))

    # Down and up again: nothing is lost, the photos keep their keys.
    await _migrate(engine, "downgrade", "0012")
    async with engine.begin() as conn:
        keys = (await conn.execute(text("SELECT id, storage_key FROM tour_images"))).all()
        assert {k.id for k in keys} == set(photos) and all(k.storage_key for k in keys)
    await _migrate(engine, "upgrade", "0013")
    async with engine.begin() as conn:
        assert (await conn.execute(text("SELECT count(*) FROM media"))).scalar_one() == 3


async def test_downgrade_keeps_photos_added_through_media(
    engine: AsyncEngine, photos: dict[UUID, UUID]
) -> None:
    await _migrate(engine, "upgrade", "0013")
    async with engine.begin() as conn:
        image_id = next(iter(photos))
        await conn.execute(
            text(
                'UPDATE media SET variants = \'{"large": {"key": "m/x/large-1.webp"}}\''
                " WHERE id = (SELECT media_id FROM tour_images WHERE id = :i)"
            ),
            {"i": image_id},
        )
        await conn.execute(
            text("UPDATE tour_images SET storage_key = NULL WHERE id = :i"), {"i": image_id}
        )
    await _migrate(engine, "downgrade", "0012")
    async with engine.begin() as conn:
        key = await conn.execute(
            text("SELECT storage_key FROM tour_images WHERE id = :i"), {"i": image_id}
        )
        assert key.scalar_one() == "m/x/large-1.webp"


async def test_0014_drops_the_key_and_brings_it_back(
    engine: AsyncEngine, photos: dict[UUID, UUID]
) -> None:
    await _migrate(engine, "upgrade", "0014")
    async with engine.begin() as conn:
        columns = await conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns"
                " WHERE table_name = 'tour_images'"
            )
        )
        assert "storage_key" not in {c for (c,) in columns}
        assert (await conn.execute(text("SELECT count(*) FROM tour_images"))).scalar_one() == 3
    await _migrate(engine, "downgrade", "0013")
    async with engine.begin() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT i.storage_key, m.variants->'large'->>'key' AS large"
                    " FROM tour_images AS i JOIN media AS m ON m.id = i.media_id"
                )
            )
        ).all()
        assert len(rows) == 3 and all(r.storage_key == r.large for r in rows)
