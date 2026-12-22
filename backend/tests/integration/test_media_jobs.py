"""The media_backfill and media_reconcile tick jobs (Task M2.4)."""

import os
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
import structlog
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.media import MediaStatus
from app.core.clock import utc_now
from app.core.images import make_variants
from app.core.storage import LocalStorage
from app.media_config import LARGE
from app.modules.media import lifecycle
from app.modules.media.lifecycle import backfill, reconcile, reconcile_due
from app.modules.media.models import Media
from tests.factories import make_media, make_provider
from tests.helpers import image_bytes, media_context

Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
def stores(tmp_path: Path) -> tuple[LocalStorage, LocalStorage]:
    public = LocalStorage(str(tmp_path / "public"), "http://test/media")
    private = LocalStorage(str(tmp_path / "private"), "http://test/private", b"s" * 32)
    return public, private


@pytest.fixture
def worker_sessions(db_session: AsyncSession) -> Sessions:
    return async_sessionmaker(
        bind=db_session.bind, join_transaction_mode="create_savepoint", expire_on_commit=False
    )


def _large(size: tuple[int, int]) -> bytes:
    """A photo as the old upload path stored it: one WebP of at most 2048 px."""
    return make_variants(image_bytes(size=size), [LARGE]).sizes["large"].data


async def _legacy(session: AsyncSession, owner: Any, public: LocalStorage, data: bytes) -> Media:
    key = f"tours/{owner.id}/{len(data)}-{id(data)}.webp"
    await public.save(key, data)
    return await make_media(
        session,
        owner,
        key=key,
        variants={"large": {"key": key}},
        width=None,
        height=None,
        size_bytes=None,
        attached_type="tour",
        attached_id=owner.id,
    )


async def test_backfill_makes_the_missing_sizes(
    db_session: AsyncSession, worker_sessions: Sessions, stores: Any
) -> None:
    public, private = stores
    owner = await make_provider(db_session)
    data = _large((1600, 1200))
    item = await _legacy(db_session, owner, public, data)
    modern = await make_media(db_session, owner, width=64, height=48)  # has its sizes: skipped
    ctx = media_context(public, private)

    assert await backfill(worker_sessions, ctx) == {
        "media_backfilled": 1,
        "media_backfill_left": 0,
    }
    await db_session.refresh(item)
    large_key = f"tours/{owner.id}/{len(data)}-{id(data)}.webp"
    assert item.variants["large"] == {"key": large_key, "w": 1600, "h": 1200, "bytes": len(data)}
    assert (item.width, item.height) == (1600, 1200)
    for name, side in (("thumb", 320), ("medium", 960)):
        variant = item.variants[name]
        assert variant["key"].startswith(f"m/{item.id}/{name}-")
        with Image.open(BytesIO(await public.get(variant["key"], 10**7))) as picture:
            assert picture.format == "WEBP" and max(picture.size) == side
            assert (variant["w"], variant["h"]) == picture.size
    assert item.size_bytes == sum(v["bytes"] for v in item.variants.values())
    assert item.status == MediaStatus.READY and item.attached_type == "tour"
    await db_session.refresh(modern)
    assert "thumb" not in modern.variants  # not legacy: left alone
    # Finished: nothing more to do, ever.
    assert await backfill(worker_sessions, ctx) == {"media_backfilled": 0, "media_backfill_left": 0}


async def test_a_broken_or_missing_file_is_marked_and_not_tried_again(
    db_session: AsyncSession, worker_sessions: Sessions, stores: Any
) -> None:
    public, private = stores
    owner = await make_provider(db_session)
    broken = await _legacy(db_session, owner, public, b"not an image")
    missing = await make_media(
        db_session, owner, key="tours/x/gone.webp", variants={"large": {"key": "tours/x/gone.webp"}}
    )
    counts = await backfill(worker_sessions, media_context(public, private))
    assert counts == {"media_backfilled": 0, "media_backfill_left": 0}
    for item in (broken, missing):
        await db_session.refresh(item)
        assert item.error_code == "backfill_failed"
        assert item.status == MediaStatus.READY  # still shown as it is


async def test_backfill_stops_at_its_batch_and_time(
    db_session: AsyncSession, worker_sessions: Sessions, stores: Any
) -> None:
    public, private = stores
    owner = await make_provider(db_session)
    for size in ((100, 80), (120, 90), (140, 100)):
        await _legacy(db_session, owner, public, _large(size))
    ctx = media_context(public, private)
    assert await backfill(worker_sessions, ctx, limit=2) == {
        "media_backfilled": 2,
        "media_backfill_left": 1,
    }
    ticks = iter([0.0, 100.0])  # no time left after the first look
    counts = await backfill(worker_sessions, ctx, seconds=25, clock=lambda: next(ticks))
    assert counts == {"media_backfilled": 0, "media_backfill_left": 1}


async def test_an_item_removed_meanwhile_keeps_nothing(
    db_session: AsyncSession, worker_sessions: Sessions, stores: Any
) -> None:
    public, private = stores
    owner = await make_provider(db_session)
    item = await _legacy(db_session, owner, public, _large((200, 150)))

    class Racing(LocalStorage):
        async def save(self, key: str, data: bytes, **headers: Any) -> None:
            await super().save(key, data, **headers)
            async with worker_sessions() as s, s.begin():
                found = await s.get(Media, item.id)
                assert found is not None
                found.status = MediaStatus.DELETED

    racing = Racing(str(public.root), public.base_url)
    counts = await backfill(worker_sessions, media_context(racing, private))
    assert counts["media_backfilled"] == 0
    left = sorted(p.name for p in public.root.rglob("*") if p.is_file())  # noqa: ASYNC240
    assert len(left) == 1  # only the old large file, which cleanup removes with the item


async def test_reconcile_logs_unknown_keys_and_old_raw_uploads(
    db_session: AsyncSession,
    worker_sessions: Sessions,
    stores: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    public, private = stores
    owner = await make_provider(db_session)
    known = await make_media(db_session, owner)
    await public.save(known.variants["large"]["key"], b"x")
    await public.save("tours/legacy/unknown.webp", b"x")
    await public.save("other/ignored.txt", b"x")  # not ours to judge
    fresh = await make_media(db_session, owner, status="pending")
    await private.save(fresh.raw_key, b"x")
    stale = await make_media(db_session, owner, status="pending")
    await private.save(stale.raw_key, b"x")
    await private.save("raw/nobody", b"x")
    now = utc_now()
    old = (now - timedelta(days=2)).timestamp()
    os.utime(private.root / stale.raw_key, (old, old))

    # Not capture_logs(): a logger that was used before keeps the settings of that moment, so it
    # sees nothing once an earlier test made this module log.
    capture = structlog.testing.LogCapture()
    monkeypatch.setattr(lifecycle, "log", structlog.wrap_logger(None, processors=[capture]))
    counts = await reconcile(worker_sessions, media_context(public, private), now)
    assert counts == {"media_keys_checked": 5, "media_orphans": 3}
    found = {(e["key"], e["reason"]) for e in capture.entries if e["event"] == "media_orphan_found"}
    assert found == {
        ("tours/legacy/unknown.webp", "unknown"),
        ("raw/nobody", "unknown"),
        (stale.raw_key, "old_raw"),
    }
    # Nothing was deleted.
    assert await private.head("raw/nobody") is not None
    assert await public.head("tours/legacy/unknown.webp") is not None


async def test_reconcile_respects_its_key_limit(
    db_session: AsyncSession, worker_sessions: Sessions, stores: Any
) -> None:
    public, private = stores
    for index in range(5):
        await public.save(f"m/x/{index}.webp", b"x")
    counts = await reconcile(worker_sessions, media_context(public, private), utc_now(), limit=3)
    assert counts == {"media_keys_checked": 3, "media_orphans": 3}
    assert await reconcile(worker_sessions, media_context(private, private), utc_now()) == {
        "media_keys_checked": 0,
        "media_orphans": 0,
    }


def test_reconcile_runs_on_the_first_tick_of_monday() -> None:
    monday = datetime(2026, 12, 21, 0, 17, tzinfo=UTC)
    assert reconcile_due(monday)
    assert reconcile_due(monday + timedelta(minutes=5))
    assert not reconcile_due(monday + timedelta(minutes=35))  # the next tick
    assert not reconcile_due(monday + timedelta(hours=2))
    assert not reconcile_due(monday - timedelta(hours=1))  # Sunday night
