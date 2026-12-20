from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.clock import utc_now
from app.modules.media.api import cleanup_media
from app.modules.tours.models import Tour, TourStatus
from app.modules.users.models import User
from tests.factories import make_provider, make_tour
from tests.helpers import auth_headers, image_bytes

TOURS = "/api/v1/provider/tours"


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session)


@pytest.fixture
async def tour(db_session: AsyncSession, provider: User) -> Tour:
    return await make_tour(db_session, provider, with_image=False)


async def _upload(
    client: AsyncClient, user: User, tour: Tour, data: bytes | None = None, **form: Any
) -> Response:
    return await client.post(
        f"{TOURS}/{tour.id}/images",
        headers=auth_headers(user),
        files={"file": ("../../evil.jpg", image_bytes() if data is None else data, "image/jpeg")},
        data=form,
    )


async def cleanup(app: FastAPI) -> dict[str, int]:
    return await cleanup_media(app.state.worker.sessions, app.state.media, utc_now())


def _files(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.is_file()]


async def test_upload_returns_a_working_url(
    client: AsyncClient, provider: User, tour: Tour, media_root: Path
) -> None:
    r = await _upload(client, provider, tour, alt_text="  Temple at dawn ")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["alt_text"] == "Temple at dawn"
    assert body["url"] == body["urls"]["large"]
    assert body["url"].startswith(f"http://test/media/m/{body['media_id']}/large-")
    assert set(body["urls"]) == {"thumb", "medium", "large"}
    assert "evil" not in body["url"]
    for url in body["urls"].values():
        served = await client.get(url)
        assert served.status_code == 200
        assert served.headers["content-type"] == "image/webp"
    assert len(_files(media_root)) == 3  # one per size


async def test_bad_uploads(
    client: AsyncClient, provider: User, tour: Tour, media_root: Path
) -> None:
    r = await _upload(client, provider, tour, b"not an image")
    assert r.status_code == 415
    assert r.json()["error"]["code"] == "UNSUPPORTED_MEDIA_TYPE"
    assert (await _upload(client, provider, tour, alt_text="x" * 201)).status_code == 422
    assert (await _upload(client, provider, tour, alt_text="a\x00b")).status_code == 422
    missing = await client.post(f"{TOURS}/{tour.id}/images", headers=auth_headers(provider))
    assert missing.status_code == 422
    assert _files(media_root) == []


async def test_file_size_limit_is_exactly_5_mb(
    client: AsyncClient, provider: User, tour: Tour
) -> None:
    limit = 5 * 1024 * 1024
    jpeg = image_bytes()
    exact = jpeg + b"\0" * (limit - len(jpeg))  # trailing bytes are ignored by decoders
    assert (await _upload(client, provider, tour, exact)).status_code == 201
    r = await _upload(client, provider, tour, exact + b"\0")
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


async def test_at_most_ten_images(
    client: AsyncClient, provider: User, tour: Tour, media_root: Path
) -> None:
    for _ in range(10):
        assert (await _upload(client, provider, tour)).status_code == 201
    r = await _upload(client, provider, tour)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "TOO_MANY_IMAGES"
    assert len(_files(media_root)) == 30  # three sizes each


async def test_reorder_and_delete(
    app: FastAPI, client: AsyncClient, provider: User, tour: Tour, media_root: Path
) -> None:
    h = auth_headers(provider)
    ids = [(await _upload(client, provider, tour)).json()["id"] for _ in range(3)]
    order_url = f"{TOURS}/{tour.id}/images/order"
    wanted = [ids[2], ids[0], ids[1]]
    r = await client.patch(order_url, headers=h, json={"image_ids": wanted})
    assert r.status_code == 200, r.text
    assert [i["id"] for i in r.json()] == wanted
    detail = (await client.get(f"{TOURS}/{tour.id}", headers=h)).json()
    assert [i["id"] for i in detail["images"]] == wanted

    for bad in (ids[:2], [*ids, str(uuid7())], [ids[0], ids[0], ids[1]], []):
        r = await client.patch(order_url, headers=h, json={"image_ids": bad})
        assert r.status_code == 422, bad
        assert r.json()["error"]["code"] == "INVALID_IMAGE_ORDER"

    gone = f"{TOURS}/{tour.id}/images/{ids[0]}"
    assert (await client.delete(gone, headers=h)).status_code == 204
    assert (await client.delete(gone, headers=h)).status_code == 404
    await cleanup(app)  # the files go with the next cleanup
    assert len(_files(media_root)) == 6
    added = (await _upload(client, provider, tour)).json()
    detail = (await client.get(f"{TOURS}/{tour.id}", headers=h)).json()
    assert [i["id"] for i in detail["images"]] == [ids[2], ids[1], added["id"]]


async def test_deleting_a_draft_removes_its_files(
    app: FastAPI, client: AsyncClient, provider: User, tour: Tour, media_root: Path
) -> None:
    await _upload(client, provider, tour)
    r = await client.delete(f"{TOURS}/{tour.id}", headers=auth_headers(provider))
    assert r.status_code == 204
    await cleanup(app)  # the files go with the next cleanup
    assert _files(media_root) == []


async def test_locked_and_foreign_tours(
    client: AsyncClient, db_session: AsyncSession, provider: User, media_root: Path
) -> None:
    locked = await make_tour(db_session, provider, status=TourStatus.published)
    foreign = await make_tour(db_session, await make_provider(db_session))
    h = auth_headers(provider)
    for target, expected in ((locked, 409), (foreign, 404)):
        base = f"{TOURS}/{target.id}/images"
        assert (await _upload(client, provider, target)).status_code == expected
        assert (await client.delete(f"{base}/{uuid7()}", headers=h)).status_code == expected
        r = await client.patch(f"{base}/order", headers=h, json={"image_ids": []})
        assert r.status_code == expected
    assert _files(media_root) == []
