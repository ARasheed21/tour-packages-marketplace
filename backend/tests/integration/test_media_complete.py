"""What changes while `complete` waits for the storage. No row is locked meanwhile."""

import asyncio
import threading
import uuid
from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from typing import Any

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.media import MediaStatus
from app.core.errors import NotFoundError, UnprocessableError
from app.core.storage import ObjectInfo, S3Storage
from app.gateway import UpstreamUnavailable
from app.modules.media.models import Media
from app.modules.media.service import MediaService
from tests.factories import make_media, make_provider
from tests.helpers import media_context

Sessions = async_sessionmaker[AsyncSession]


class Bucket:
    """Says that the file is there, after something else happened."""

    def __init__(self, meanwhile: Callable[[], Awaitable[None]], size: int = 1000) -> None:
        self.meanwhile = meanwhile
        self.size = size
        self.deleted: list[str] = []

    async def head(self, _: str) -> ObjectInfo:
        await self.meanwhile()
        return ObjectInfo(self.size, "image/jpeg")

    async def delete(self, key: str) -> None:
        self.deleted.append(key)


async def _pending(sessions: Sessions) -> tuple[uuid.UUID, uuid.UUID]:
    async with sessions() as s:
        owner = await make_provider(s)
        item = await make_media(s, owner, status="pending")
        await s.commit()
        return item.id, owner.id


def _becomes(sessions: Sessions, media_id: uuid.UUID, status: MediaStatus) -> Any:
    async def change() -> None:
        async with sessions() as s, s.begin():
            await s.execute(update(Media).where(Media.id == media_id).values(status=status))

    return change


async def _status(sessions: Sessions, media_id: uuid.UUID) -> str:
    async with sessions() as s:
        return str((await s.get_one(Media, media_id)).status)


async def test_the_other_of_two_was_faster(sessions: Sessions) -> None:
    """A double click: the photo is processed already, and must not be processed again."""
    media_id, owner_id = await _pending(sessions)
    bucket: Any = Bucket(_becomes(sessions, media_id, MediaStatus.READY))
    async with sessions() as s:
        item = await MediaService(s, media_context(bucket, bucket)).complete(media_id, owner_id)
        assert item.status == MediaStatus.READY
    assert await _status(sessions, media_id) == MediaStatus.READY


async def test_deleted_meanwhile(sessions: Sessions) -> None:
    media_id, owner_id = await _pending(sessions)
    bucket: Any = Bucket(_becomes(sessions, media_id, MediaStatus.DELETED))
    async with sessions() as s:
        with pytest.raises(NotFoundError):
            await MediaService(s, media_context(bucket, bucket)).complete(media_id, owner_id)
    assert await _status(sessions, media_id) == MediaStatus.DELETED


async def test_a_wrong_size_is_deleted_without_holding_a_connection(sessions: Sessions) -> None:
    media_id, owner_id = await _pending(sessions)

    async def nothing() -> None: ...

    bucket: Any = Bucket(nothing, size=999)
    held: list[bool] = []
    async with sessions() as s:
        delete = bucket.delete

        async def watched(key: str) -> None:
            held.append(s.in_transaction())
            await delete(key)

        bucket.delete = watched
        with pytest.raises(UnprocessableError):
            await MediaService(s, media_context(bucket, bucket)).complete(media_id, owner_id)
    assert (bucket.deleted, held) == ([f"raw/{media_id}"], [False])


def _refused(status: int) -> ClientError:
    return ClientError({"ResponseMetadata": {"HTTPStatusCode": status}}, "HeadObject")  # type: ignore[typeddict-item]


@pytest.mark.parametrize(
    ("problem", "answered_as"),
    [
        (EndpointConnectionError(endpoint_url="https://storage.lab"), UpstreamUnavailable),
        (_refused(503), UpstreamUnavailable),
        (_refused(403), ClientError),  # our key is wrong: that stays an error with an alert
        (KeyError("a bug"), KeyError),
    ],
)
async def test_only_a_storage_that_is_down_is_called_so(
    sessions: Sessions, problem: Exception, answered_as: type[Exception]
) -> None:
    media_id, owner_id = await _pending(sessions)

    async def fail() -> None:
        raise problem

    bucket: Any = Bucket(fail)
    async with sessions() as s:
        with pytest.raises(answered_as):
            await MediaService(s, media_context(bucket, bucket)).complete(media_id, owner_id)


async def test_a_silent_storage_leaves_the_shared_threads_alone() -> None:
    """The network's name lookups use the same threads as `asyncio.to_thread`."""
    go_on = threading.Event()
    client: Any = SimpleNamespace(delete_object=lambda **_: go_on.wait(10))
    storage = S3Storage(client, "b", "https://storage.lab")
    stuck = [asyncio.create_task(storage.delete("k")) for _ in range(50)]
    try:
        await asyncio.sleep(0.1)
        async with asyncio.timeout(1):
            assert await asyncio.to_thread(lambda: "free") == "free"
    finally:
        go_on.set()
        await asyncio.gather(*stuck)
