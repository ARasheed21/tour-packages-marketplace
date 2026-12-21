from pathlib import Path
from typing import Any, Protocol

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.clock import utc_now
from app.modules.media.api import cleanup_media
from app.modules.tours.models import Tour, TourStatus
from app.modules.users.models import User
from tests.conftest import Drain
from tests.factories import make_provider, make_tour
from tests.helpers import add_photo, auth_headers, ready_photo

TOURS = "/api/v1/provider/tours"


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session)


@pytest.fixture
async def tour(db_session: AsyncSession, provider: User) -> Tour:
    return await make_tour(db_session, provider, with_image=False)


class Upload(Protocol):
    async def __call__(
        self, user: User, tour: Tour, data: bytes | None = None, **body: Any
    ) -> Response: ...


@pytest.fixture
def upload(client: AsyncClient, drain: Drain) -> Upload:
    async def _upload(user: User, tour: Tour, data: bytes | None = None, **body: Any) -> Response:
        return await add_photo(client, user, tour.id, drain, data, **body)

    return _upload


async def cleanup(app: FastAPI) -> dict[str, int]:
    return await cleanup_media(app.state.worker.sessions, app.state.media, utc_now())


def _files(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.is_file()]


async def test_upload_returns_a_working_url(
    client: AsyncClient, upload: Upload, provider: User, tour: Tour, media_root: Path
) -> None:
    r = await upload(provider, tour, alt_text="  Temple at dawn ")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["alt_text"] == "Temple at dawn"
    assert body["url"] == body["urls"]["large"]
    assert body["url"].startswith(f"http://test/media/m/{body['media_id']}/large-")
    assert set(body["urls"]) == {"thumb", "medium", "large"}
    for url in body["urls"].values():
        served = await client.get(url)
        assert served.status_code == 200
        assert served.headers["content-type"] == "image/webp"
    assert len(_files(media_root)) == 3  # one per size


async def test_bad_requests(
    client: AsyncClient,
    db_session: AsyncSession,
    upload: Upload,
    drain: Drain,
    provider: User,
    tour: Tour,
) -> None:
    assert (await upload(provider, tour, alt_text="x" * 201)).status_code == 422
    assert (await upload(provider, tour, alt_text="a\x00b")).status_code == 422
    url, h = f"{TOURS}/{tour.id}/images", auth_headers(provider)
    assert (await client.post(url, headers=h, json={})).status_code == 422
    # A file that is not an image fails processing, so it cannot be added.
    r = await upload(provider, tour, b"not an image")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "MEDIA_NOT_READY")
    # Somebody else's photo does not exist.
    other = await ready_photo(client, await make_provider(db_session), drain)
    r = await client.post(url, headers=h, json={"media_id": other})
    assert r.status_code == 404
    assert (await client.get(f"{TOURS}/{tour.id}", headers=h)).json()["images"] == []


async def test_the_old_upload_form_is_gone(
    client: AsyncClient, provider: User, tour: Tour, media_root: Path
) -> None:
    r = await client.post(
        f"{TOURS}/{tour.id}/images",
        headers=auth_headers(provider),
        files={"file": ("a.jpg", b"\xff\xd8\xff", "image/jpeg")},
    )
    # The gateway turns away bodies that are not JSON before the route (GW§6.5); was 422.
    assert (r.status_code, r.json()["error"]["code"]) == (415, "UNSUPPORTED_MEDIA_TYPE")
    assert _files(media_root) == []


async def test_at_most_ten_images(
    upload: Upload, provider: User, tour: Tour, media_root: Path
) -> None:
    for _ in range(10):
        assert (await upload(provider, tour)).status_code == 201
    r = await upload(provider, tour)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "TOO_MANY_IMAGES"


async def test_reorder_and_delete(
    app: FastAPI,
    client: AsyncClient,
    upload: Upload,
    provider: User,
    tour: Tour,
    media_root: Path,
) -> None:
    h = auth_headers(provider)
    ids = [(await upload(provider, tour)).json()["id"] for _ in range(3)]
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
    added = (await upload(provider, tour)).json()
    detail = (await client.get(f"{TOURS}/{tour.id}", headers=h)).json()
    assert [i["id"] for i in detail["images"]] == [ids[2], ids[1], added["id"]]


async def test_deleting_a_draft_removes_its_files(
    app: FastAPI, client: AsyncClient, upload: Upload, provider: User, tour: Tour, media_root: Path
) -> None:
    await upload(provider, tour)
    r = await client.delete(f"{TOURS}/{tour.id}", headers=auth_headers(provider))
    assert r.status_code == 204
    await cleanup(app)  # the files go with the next cleanup
    assert _files(media_root) == []


async def test_locked_and_foreign_tours(
    client: AsyncClient, upload: Upload, db_session: AsyncSession, provider: User
) -> None:
    locked = await make_tour(db_session, provider, status=TourStatus.published)
    foreign = await make_tour(db_session, await make_provider(db_session))
    h = auth_headers(provider)
    for target, expected in ((locked, 409), (foreign, 404)):
        base = f"{TOURS}/{target.id}/images"
        assert (await upload(provider, target)).status_code == expected
        assert (await client.delete(f"{base}/{uuid7()}", headers=h)).status_code == expected
        r = await client.patch(f"{base}/order", headers=h, json={"image_ids": []})
        assert r.status_code == expected
