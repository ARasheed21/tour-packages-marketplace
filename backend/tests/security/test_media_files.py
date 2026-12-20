"""Hostile uploads (M§10): nothing a user sent is ever served as it was sent."""

from io import BytesIO
from pathlib import Path

import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.models import User
from tests.conftest import Drain
from tests.factories import make_provider
from tests.helpers import auth_headers, image_bytes

HTML = b"<html><script>alert(document.cookie)</script></html>"


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session)


async def _send(client: AsyncClient, user: User, data: bytes, content_type: str) -> str:
    created = await client.post(
        "/api/v1/media/uploads",
        headers=auth_headers(user),
        json={
            "purpose": "tour_photo",
            "filename": "x",
            "content_type": content_type,
            "size_bytes": len(data),
        },
    )
    assert created.status_code == 201, created.text
    upload = created.json()["upload"]
    assert (await client.put(upload["url"], headers=auth_headers(user), content=data)).is_success
    media_id: str = created.json()["media_id"]
    return media_id


async def _view(client: AsyncClient, user: User, media_id: str) -> dict[str, object]:
    body: dict[str, object] = (
        await client.get(f"/api/v1/media/{media_id}", headers=auth_headers(user))
    ).json()
    return body


async def test_a_polyglot_loses_its_payload(
    client: AsyncClient, provider: User, drain: Drain, media_root: Path
) -> None:
    media_id = await _send(client, provider, image_bytes() + HTML, "image/jpeg")
    await drain()
    assert (await _view(client, provider, media_id))["status"] == "ready"
    for path in media_root.rglob("*.webp"):  # noqa: ASYNC240
        assert b"<script" not in path.read_bytes()  # noqa: ASYNC240


async def test_gps_never_reaches_the_public_files(
    client: AsyncClient, provider: User, drain: Drain, media_root: Path
) -> None:
    exif = Image.Exif()
    exif.get_ifd(0x8825)[2] = (30.0, 2.0, 0.0)
    media_id = await _send(client, provider, image_bytes(exif=exif.tobytes()), "image/jpeg")
    await drain()
    assert (await _view(client, provider, media_id))["status"] == "ready"
    for path in media_root.rglob("*.webp"):  # noqa: ASYNC240
        image = Image.open(BytesIO(path.read_bytes()))  # noqa: ASYNC240
        assert not image.getexif() and "exif" not in image.info


async def test_a_wrongly_named_file_is_judged_by_its_content(
    client: AsyncClient, provider: User, drain: Drain
) -> None:
    png = image_bytes("PNG")
    renamed = await _send(client, provider, png, "image/jpeg")  # a PNG called a JPEG: fine
    disguised = await _send(client, provider, HTML, "image/png")  # HTML called a PNG: not
    await drain()
    assert (await _view(client, provider, renamed))["status"] == "ready"
    failed = await _view(client, provider, disguised)
    assert (failed["status"], failed["error_code"]) == ("failed", "unsupported_content")


async def test_svg_is_refused_before_any_upload(client: AsyncClient, provider: User) -> None:
    r = await client.post(
        "/api/v1/media/uploads",
        headers=auth_headers(provider),
        json={
            "purpose": "tour_photo",
            "filename": "x.svg",
            "content_type": "image/svg+xml",
            "size_bytes": 10,
        },
    )
    assert (r.status_code, r.json()["error"]["code"]) == (415, "MEDIA_TYPE_NOT_ALLOWED")


async def test_a_decompression_bomb_fails(
    client: AsyncClient, provider: User, drain: Drain
) -> None:
    buffer = BytesIO()
    Image.new("L", (8000, 8000)).save(buffer, "PNG")  # 64 MP of zeros, a few KB packed
    media_id = await _send(client, provider, buffer.getvalue(), "image/png")
    await drain()
    failed = await _view(client, provider, media_id)
    assert (failed["status"], failed["error_code"]) == ("failed", "too_many_pixels")
