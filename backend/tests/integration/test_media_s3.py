"""Direct uploads with two buckets, against moto's S3 (M§9.1).

moto accepts presigned POST forms but does not enforce their size range, so here the policy is
read back instead; scripts/check_object_storage.py checks the real service (Task M1.1)."""

import asyncio
import base64
import json
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import requests
from botocore.exceptions import EndpointConnectionError
from fastapi import FastAPI
from httpx import AsyncClient
from moto import mock_aws
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.storage import (
    ObjectMissingError,
    ObjectTooLargeError,
    S3Storage,
    create_private_storage,
    create_storage,
)
from tests.conftest import Drain
from tests.factories import make_provider, make_tour
from tests.helpers import auth_headers, image_bytes
from tests.integration.test_s3_storage import ENDPOINT, S3, _with

REGION = {"LocationConstraint": "eu-central-1"}


@pytest.fixture
def buckets(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[S3Storage, S3Storage]]:
    monkeypatch.setenv("MOTO_S3_CUSTOM_ENDPOINTS", ENDPOINT)
    with mock_aws():
        settings = _with(**S3)
        public, private = create_storage(settings), create_private_storage(settings)
        assert isinstance(public, S3Storage) and isinstance(private, S3Storage)
        public.client.create_bucket(Bucket="images", CreateBucketConfiguration=REGION)
        private.client.create_bucket(Bucket="private", CreateBucketConfiguration=REGION)
        yield public, private


@pytest.fixture
def direct(app: FastAPI, buckets: tuple[S3Storage, S3Storage]) -> tuple[S3Storage, S3Storage]:
    public, private = buckets
    app.state.media.public, app.state.media.private = public, private
    app.state.media.mode = "direct"
    return public, private


def _keys(store: S3Storage) -> list[str]:
    found = store.client.list_objects_v2(Bucket=store.bucket)
    return sorted(o["Key"] for o in found.get("Contents", []))


def test_two_buckets_from_the_settings(buckets: tuple[S3Storage, S3Storage]) -> None:
    public, private = buckets
    assert (public.bucket, private.bucket) == ("images", "private")
    assert public.url("m/a.webp") == f"{ENDPOINT}/images/m/a.webp"


def test_settings_need_the_private_bucket() -> None:
    with pytest.raises(ValueError, match="S3_PRIVATE_BUCKET"):
        _with(**(S3 | {"s3_private_bucket": None}))
    with pytest.raises(ValueError, match="must not be the public"):
        _with(**(S3 | {"s3_private_bucket": "images"}))
    assert _with(**S3).media_upload_mode_in_use == "direct"
    assert _with().media_upload_mode_in_use == "proxy"  # local disk


async def test_store_helpers(buckets: tuple[S3Storage, S3Storage]) -> None:
    _, private = buckets
    assert await private.head("nothing") is None
    await private.save("d/x.pdf", b"%PDF-", content_type="application/pdf", cache_control=None)
    info = await private.head("d/x.pdf")
    assert info is not None and (info.size, info.content_type) == (5, "application/pdf")
    assert await private.get("d/x.pdf", 5) == b"%PDF-"
    with pytest.raises(ObjectTooLargeError):
        await private.get("d/x.pdf", 4)
    with pytest.raises(ObjectMissingError):
        await private.get("nothing", 4)
    link = private.presign_get("d/x.pdf", timedelta(minutes=10), "a b.pdf")
    served = requests.get(link, timeout=5)  # noqa: ASYNC210
    assert served.status_code == 200 and served.content == b"%PDF-"
    assert "attachment" in served.headers["content-disposition"]


async def test_a_direct_upload(
    client: AsyncClient,
    db_session: AsyncSession,
    direct: tuple[S3Storage, S3Storage],
    drain: Drain,
    media_root: Path,
) -> None:
    public, private = direct
    provider = await make_provider(db_session)
    data = image_bytes(size=(1200, 900))
    created = await client.post(
        "/api/v1/media/uploads",
        headers=auth_headers(provider),
        json={
            "purpose": "tour_photo",
            "filename": "a.jpg",
            "content_type": "image/jpeg",
            "size_bytes": len(data),
        },
    )
    assert created.status_code == 201, created.text
    media_id, upload = created.json()["media_id"], created.json()["upload"]
    assert (upload["mode"], upload["method"]) == ("direct", "POST")
    assert upload["url"] == f"{ENDPOINT}/private"
    assert upload["fields"]["key"] == f"raw/{media_id}"
    policy: dict[str, Any] = json.loads(base64.b64decode(upload["fields"]["policy"]))
    assert ["content-length-range", 1, len(data)] in policy["conditions"]
    assert {"Content-Type": "image/jpeg"} in policy["conditions"]

    # The browser posts the form straight to the bucket; the API never sees the bytes.
    sent = requests.post(  # noqa: ASYNC210
        upload["url"], data=upload["fields"], files={"file": ("a.jpg", data)}, timeout=5
    )
    assert sent.status_code in (200, 204)
    assert _keys(private) == [f"raw/{media_id}"] and _keys(public) == []

    done = await client.post(f"/api/v1/media/{media_id}/complete", headers=auth_headers(provider))
    assert (done.status_code, done.json()["status"]) == (202, "uploaded")
    await drain()
    item = (await client.get(f"/api/v1/media/{media_id}", headers=auth_headers(provider))).json()
    assert item["status"] == "ready"
    assert _keys(private) == []  # the raw file is gone
    stored = _keys(public)
    assert len(stored) == 3 and all(k.startswith(f"m/{media_id}/") for k in stored)
    head = public.client.head_object(Bucket="images", Key=stored[0])
    assert head["ContentType"] == "image/webp" and "immutable" in head["CacheControl"]
    assert item["urls"]["large"].startswith(f"{ENDPOINT}/images/m/{media_id}/large-")
    assert not list(media_root.rglob("*"))  # nothing on local disk  # noqa: ASYNC240

    tour = await make_tour(db_session, provider, with_image=False)
    r = await client.post(
        f"/api/v1/provider/tours/{tour.id}/images",
        headers=auth_headers(provider),
        json={"media_id": media_id},
    )
    assert r.status_code == 201, r.text


@pytest.mark.parametrize("how", ["gone", "silent"])
async def test_complete_while_the_storage_is_down(
    client: AsyncClient,
    db_session: AsyncSession,
    direct: tuple[S3Storage, S3Storage],
    monkeypatch: pytest.MonkeyPatch,
    how: str,
) -> None:
    _, private = direct
    provider = await make_provider(db_session)
    created = await client.post(
        "/api/v1/media/uploads",
        headers=auth_headers(provider),
        json={
            "purpose": "tour_photo",
            "filename": "a.jpg",
            "content_type": "image/jpeg",
            "size_bytes": 5,
        },
    )
    media_id = created.json()["media_id"]
    held: list[bool] = []

    async def down(_: str) -> None:
        held.append(db_session.in_transaction())
        if how == "silent":
            await asyncio.sleep(30)
        raise EndpointConnectionError(endpoint_url=ENDPOINT)

    monkeypatch.setattr("app.modules.media.service.STORAGE_SECONDS", 0.1)
    with monkeypatch.context() as patched:
        patched.setattr(private, "head", down)
        r = await client.post(f"/api/v1/media/{media_id}/complete", headers=auth_headers(provider))
    assert (r.status_code, r.json()["error"]["code"]) == (502, "UPSTREAM_UNAVAILABLE")
    assert held == [False], "it kept a database connection while it waited for the storage"

    await private.save(f"raw/{media_id}", b"12345")
    r = await client.post(f"/api/v1/media/{media_id}/complete", headers=auth_headers(provider))
    assert (r.status_code, r.json()["status"]) == (202, "uploaded")


async def test_an_oversized_direct_upload_is_refused_on_complete(
    client: AsyncClient, db_session: AsyncSession, direct: tuple[S3Storage, S3Storage]
) -> None:
    """Where a bucket ignored the size range, complete still compares the size (fallback)."""
    _, private = direct
    provider = await make_provider(db_session)
    created = await client.post(
        "/api/v1/media/uploads",
        headers=auth_headers(provider),
        json={
            "purpose": "tour_photo",
            "filename": "a.jpg",
            "content_type": "image/jpeg",
            "size_bytes": 100,
        },
    )
    media_id, upload = created.json()["media_id"], created.json()["upload"]
    policy = json.loads(base64.b64decode(upload["fields"]["policy"]))
    assert ["content-length-range", 1, 100] in policy["conditions"]  # as announced, no more
    requests.post(  # noqa: ASYNC210
        upload["url"], data=upload["fields"], files={"file": ("a.jpg", b"x" * 5000)}, timeout=5
    )
    r = await client.post(f"/api/v1/media/{media_id}/complete", headers=auth_headers(provider))
    assert (r.status_code, r.json()["error"]["code"]) == (422, "MEDIA_SIZE_MISMATCH")
    assert _keys(private) == []
