"""The MediaProcess worker step and the media_cleanup job."""

import asyncio
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.media import MediaStatus
from app.core.clock import utc_now
from app.core.storage import LocalStorage
from app.modules.media.lifecycle import cleanup
from app.modules.media.models import Media
from app.modules.media.processing import MediaProcess
from app.modules.users.models import User
from tests.factories import make_media, make_provider
from tests.helpers import image_bytes, media_context

Sessions = async_sessionmaker[AsyncSession]


class RecordingStorage(LocalStorage):
    """Local disk that remembers every key written, and can be made to fail."""

    def __init__(self, root: str, base_url: str, secret: bytes | None = None) -> None:
        super().__init__(root, base_url, secret)
        self.saved: list[str] = []
        self.deleted: list[str] = []
        self.failing = False

    async def save(self, key: str, data: bytes, **headers: Any) -> None:
        if self.failing:
            raise ConnectionError("store unreachable")
        self.saved.append(key)
        await super().save(key, data, **headers)

    async def delete(self, key: str) -> None:
        if self.failing:
            raise ConnectionError("store unreachable")
        self.deleted.append(key)
        await super().delete(key)


@pytest.fixture
def stores(tmp_path: Path) -> tuple[RecordingStorage, RecordingStorage]:
    public = RecordingStorage(str(tmp_path / "public"), "http://test/media")
    private = RecordingStorage(str(tmp_path / "private"), "http://test/private", b"s" * 32)
    return public, private


@pytest.fixture
def worker_sessions(db_session: AsyncSession) -> Sessions:
    """The test's connection: its writes roll back with it."""
    return async_sessionmaker(
        bind=db_session.bind, join_transaction_mode="create_savepoint", expire_on_commit=False
    )


async def _uploaded(
    session: AsyncSession, owner: User, private: LocalStorage, data: bytes, **fields: Any
) -> Media:
    item = await make_media(
        session,
        owner,
        status="uploaded",
        next_attempt_at=utc_now() - timedelta(seconds=1),
        declared_size=len(data),
        **fields,
    )
    assert item.raw_key is not None
    await private.save(item.raw_key, data)
    return item


async def test_an_upload_becomes_three_sizes(
    db_session: AsyncSession, worker_sessions: Sessions, stores: Any
) -> None:
    public, private = stores
    owner = await make_provider(db_session)
    item = await _uploaded(db_session, owner, private, image_bytes(size=(3000, 2000)))
    step = MediaProcess(media_context(public, private))
    result = await step.run(worker_sessions)
    assert result.done == 1 and result.next_due is None
    await db_session.refresh(item)
    assert item.status == MediaStatus.READY and item.raw_key is None
    assert {n: (v["w"], v["h"]) for n, v in item.variants.items()} == {
        "large": (2048, 1365),
        "medium": (960, 640),
        "thumb": (320, 213),
    }
    assert item.size_bytes == sum(v["bytes"] for v in item.variants.values())
    assert item.checksum_sha256 and item.expires_at is not None
    assert all(key.startswith(f"m/{item.id}/") for key in public.saved)
    assert private.deleted == [f"raw/{item.id}"]


async def test_the_public_store_only_ever_gets_processed_files(
    db_session: AsyncSession, worker_sessions: Sessions, stores: Any
) -> None:
    """Anti-goal: a raw upload is never readable from the public bucket."""
    public, private = stores
    owner = await make_provider(db_session)
    await _uploaded(db_session, owner, private, image_bytes())
    await _uploaded(db_session, owner, private, b"%PDF-1.7 x", purpose="document")
    await _uploaded(db_session, owner, private, b"GIF89a junk")
    step = MediaProcess(media_context(public, private), batch_size=10)
    await step.run(worker_sessions)
    assert public.saved and all(k.startswith("m/") and k.endswith(".webp") for k in public.saved)
    assert not any(k.startswith("raw/") for k in public.saved)
    assert [k for k in private.saved if k.startswith("d/")]  # the document stays private


async def test_store_errors_are_retried_then_fail(
    db_session: AsyncSession, worker_sessions: Sessions, stores: Any
) -> None:
    public, private = stores
    owner = await make_provider(db_session)
    item = await _uploaded(db_session, owner, private, image_bytes())
    public.failing = True
    step = MediaProcess(media_context(public, private))
    for attempt in (1, 2):
        await step.run(worker_sessions)
        await db_session.refresh(item)
        assert (item.status, item.attempts) == (MediaStatus.UPLOADED, attempt)
        assert item.next_attempt_at is not None and item.next_attempt_at > utc_now()
        item.next_attempt_at = utc_now() - timedelta(seconds=1)  # time passes
        await db_session.flush()
    await step.run(worker_sessions)
    await db_session.refresh(item)
    assert (item.status, item.error_code) == (MediaStatus.FAILED, "storage_error")


async def test_a_missing_raw_file_fails_the_item(
    db_session: AsyncSession, worker_sessions: Sessions, stores: Any
) -> None:
    public, private = stores
    owner = await make_provider(db_session)
    item = await _uploaded(db_session, owner, private, image_bytes())
    assert item.raw_key is not None
    await private.delete(item.raw_key)
    await MediaProcess(media_context(public, private)).run(worker_sessions)
    await db_session.refresh(item)
    assert (item.status, item.error_code) == (MediaStatus.FAILED, "missing_upload")


async def test_too_many_pixels(
    db_session: AsyncSession, worker_sessions: Sessions, stores: Any
) -> None:
    public, private = stores
    owner = await make_provider(db_session)
    item = await _uploaded(db_session, owner, private, image_bytes("PNG", size=(5000, 4000)))
    raw_key = item.raw_key
    await MediaProcess(media_context(public, private)).run(worker_sessions)
    await db_session.refresh(item)
    assert (item.status, item.error_code) == (MediaStatus.FAILED, "too_many_pixels")
    assert public.saved == [] and private.deleted == [raw_key]
    assert item.raw_key is None  # its file is gone, so it takes no storage


async def test_two_workers_never_take_the_same_item(sessions: Sessions, stores: Any) -> None:
    public, private = stores
    async with sessions() as s:
        owner = await make_provider(s)
        ids = [(await _uploaded(s, owner, private, image_bytes())).id for _ in range(4)]
        await s.commit()
    ctx = media_context(public, private)
    first, second = MediaProcess(ctx), MediaProcess(ctx)
    results = await asyncio.gather(first.run(sessions), second.run(sessions))
    assert sum(r.done for r in results) == 4
    async with sessions() as s:
        rows = (await s.execute(select(Media).where(Media.id.in_(ids)))).scalars().all()
        assert {r.status for r in rows} == {MediaStatus.READY}
        assert {r.attempts for r in rows} == {1}
    assert len(public.saved) == 12  # each item processed once, three sizes


# --- cleanup -----------------------------------------------------------------------


async def test_cleanup_removes_what_is_due_and_keeps_the_rest(
    db_session: AsyncSession, worker_sessions: Sessions, stores: Any
) -> None:
    public, private = stores
    owner = await make_provider(db_session)
    now = utc_now()
    past, future = now - timedelta(minutes=1), now + timedelta(hours=1)
    due = [
        await make_media(db_session, owner, status="pending", expires_at=past),
        await make_media(db_session, owner, expires_at=past),  # ready, never attached
        await make_media(db_session, owner, status="deleted", expires_at=now),
        await make_media(db_session, owner, status="failed"),
    ]
    await db_session.execute(
        update(Media).where(Media.id == due[3].id).values(updated_at=now - timedelta(hours=25))
    )
    kept = [
        await make_media(db_session, owner, status="pending", expires_at=future),
        await make_media(db_session, owner, expires_at=future),
        await make_media(db_session, owner, status="failed"),  # recent: the owner sees why
        await make_media(
            db_session, owner, attached_type="tour", attached_id=owner.id, attached_at=now
        ),
    ]
    for item in due + kept:
        for key in [item.raw_key, *(v["key"] for v in item.variants.values())]:
            if key:
                await (private if key.startswith("raw/") else public).save(key, b"x")
    counts = await cleanup(worker_sessions, media_context(public, private), now)
    assert counts == {"media_deleted": 4, "media_reset": 0, "media_raw_swept": 0}
    left = set((await db_session.execute(select(Media.id))).scalars())
    assert left == {k.id for k in kept}
    assert sorted(public.deleted + private.deleted) == sorted(
        k for d in due for k in [d.raw_key, *(v["key"] for v in d.variants.values())] if k
    )


async def test_cleanup_resets_stuck_items_and_sweeps_raw_files(
    db_session: AsyncSession, worker_sessions: Sessions, stores: Any
) -> None:
    public, private = stores
    owner = await make_provider(db_session)
    now = utc_now()
    stuck = await make_media(db_session, owner, status="processing")
    leftover = await make_media(db_session, owner, raw_key="raw/left", expires_at=None)
    await private.save("raw/left", b"x")
    await db_session.execute(
        update(Media)
        .where(Media.id.in_([stuck.id, leftover.id]))
        .values(updated_at=now - timedelta(minutes=11))
    )
    counts = await cleanup(worker_sessions, media_context(public, private), now)
    assert counts == {"media_deleted": 0, "media_reset": 1, "media_raw_swept": 1}
    await db_session.refresh(stuck)
    await db_session.refresh(leftover)
    assert stuck.status == MediaStatus.UPLOADED
    assert leftover.raw_key is None and private.deleted == ["raw/left"]


async def test_a_failed_file_delete_keeps_the_row_for_the_next_tick(
    db_session: AsyncSession, worker_sessions: Sessions, stores: Any
) -> None:
    public, private = stores
    owner = await make_provider(db_session)
    item = await make_media(
        db_session,
        owner,
        status="deleted",
        expires_at=utc_now(),
        variants={"large": {"key": "m/x/large-1.webp"}},
    )
    public.failing = True
    ctx = media_context(public, private)
    assert (await cleanup(worker_sessions, ctx, utc_now()))["media_deleted"] == 0
    await db_session.refresh(item)
    assert item.status == MediaStatus.DELETED
    public.failing = False
    assert (await cleanup(worker_sessions, ctx, utc_now()))["media_deleted"] == 1


async def test_cleanup_skips_an_item_being_attached(sessions: Sessions, stores: Any) -> None:
    """Race: attach holds the row; cleanup must not remove it (Review focus 3)."""
    from app.modules.media import api as media_api

    public, private = stores
    ctx = media_context(public, private)
    async with sessions() as s:
        owner = await make_provider(s)
        item = await make_media(s, owner, expires_at=utc_now() - timedelta(minutes=1))
        await s.commit()
    async with sessions() as attaching:
        await media_api.attach(
            attaching, ctx, item.id, owner_id=owner.id, purpose="tour_photo", target=("x", owner.id)
        )
        counts = await cleanup(sessions, ctx, utc_now())  # meanwhile, in other connections
        assert counts["media_deleted"] == 0
        await attaching.commit()
    assert (await cleanup(sessions, ctx, utc_now()))["media_deleted"] == 0  # attached now
    async with sessions() as s:
        row = await s.get(Media, item.id)
        assert row is not None and row.attached_type == "x" and row.expires_at is None


async def test_an_upload_that_stops_the_worker_every_time_fails(
    db_session: AsyncSession, worker_sessions: Sessions, stores: Any
) -> None:
    public, private = stores
    owner = await make_provider(db_session)
    now = utc_now()
    item = await make_media(db_session, owner, status="processing", attempts=3)
    await private.save(item.raw_key, b"x")
    await db_session.execute(
        update(Media).where(Media.id == item.id).values(updated_at=now - timedelta(minutes=11))
    )
    counts = await cleanup(worker_sessions, media_context(public, private), now)
    assert counts["media_reset"] == 0
    await db_session.refresh(item)
    assert (item.status, item.error_code) == (MediaStatus.FAILED, "processing_stopped")
    assert item.next_attempt_at is None
    # The file goes with the next cleanups; the row stays a day, so the owner can see why.
    later = now + timedelta(minutes=30)
    assert (await cleanup(worker_sessions, media_context(public, private), later))[
        "media_raw_swept"
    ] == 1
    await db_session.refresh(item)
    assert item.raw_key is None and item.status == MediaStatus.FAILED


async def test_cleanup_goes_on_while_there_is_time_and_lets_owners_take_turns(
    db_session: AsyncSession, worker_sessions: Sessions, stores: Any
) -> None:
    public, private = stores
    ctx = media_context(public, private)
    busy, other = await make_provider(db_session), await make_provider(db_session)
    now = utc_now()
    many = [
        await make_media(
            db_session, busy, status="deleted", expires_at=now - timedelta(minutes=60 - i)
        )
        for i in range(6)
    ]
    one = await make_media(db_session, other, status="deleted", expires_at=now)
    removed = await make_media(db_session, other, status="deleted", expires_at=None)

    async def left() -> set[Any]:
        return set((await db_session.execute(select(Media.id))).scalars())

    # No time for more than one batch: what an admin removed, then one of each owner.
    counts = await cleanup(worker_sessions, ctx, now, limit=3, seconds=0)
    assert counts["media_deleted"] == 3
    assert await left() == {m.id for m in many[1:]}
    assert one.id != removed.id
    # With time, all batches in one run.
    counts = await cleanup(worker_sessions, ctx, now, limit=2)
    assert counts["media_deleted"] == 5
    assert await left() == set()


async def test_items_whose_files_stay_do_not_stop_the_cleanup(
    db_session: AsyncSession, worker_sessions: Sessions, stores: Any
) -> None:
    public, private = stores
    owner = await make_provider(db_session)
    for index in range(3):
        await make_media(
            db_session,
            owner,
            status="deleted",
            expires_at=utc_now(),
            variants={"large": {"key": f"m/x/large-{index}.webp"}},
        )
    public.failing = True
    counts = await cleanup(worker_sessions, media_context(public, private), utc_now(), limit=1)
    assert counts["media_deleted"] == 0  # each was tried once, and the run ended


async def test_cleanup_removes_raw_files_that_no_item_names(
    db_session: AsyncSession, worker_sessions: Sessions, stores: Any
) -> None:
    public, private = stores
    owner = await make_provider(db_session)
    waiting = await make_media(
        db_session, owner, status="pending", expires_at=utc_now() + timedelta(hours=1)
    )
    await private.save(waiting.raw_key, b"x")
    await private.save("raw/sent-again", b"x")
    ctx = media_context(public, private)
    assert (await cleanup(worker_sessions, ctx, utc_now()))["media_raw_swept"] == 0  # too new
    later = utc_now() + timedelta(minutes=30)
    assert (await cleanup(worker_sessions, ctx, later))["media_raw_swept"] == 1
    assert private.deleted == ["raw/sent-again"]
