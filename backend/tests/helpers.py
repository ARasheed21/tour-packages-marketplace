from collections.abc import Awaitable, Callable
from io import BytesIO
from typing import Any

from fastapi import FastAPI
from httpx import AsyncClient, Response
from PIL import Image
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import create_access_token
from app.modules.users.models import User


def auth_headers(user: User) -> dict[str, str]:
    token = create_access_token(
        user.id, user.role, settings=get_settings(), version=user.token_version
    )
    return {"Authorization": f"Bearer {token}"}


def refresh_cookie_from(set_cookie: str) -> str:
    """Extract the raw refresh token value from a Set-Cookie header."""
    first = set_cookie.split(";", 1)[0]
    name, _, value = first.partition("=")
    assert name.strip() == "refresh_token", set_cookie
    return value.strip().strip('"')


def image_bytes(fmt: str = "JPEG", size: tuple[int, int] = (64, 48), **save: Any) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", size, (200, 120, 40)).save(buffer, fmt, **save)
    return buffer.getvalue()


def media_context(public: Any, private: Any | None = None, **values: Any) -> Any:
    """The app's media service, on the given stores."""
    from app.integrations.media import MarketplaceMediaAccess
    from app.media_config import PURPOSES
    from app.modules.media.context import MediaContext

    return MediaContext(
        purposes=PURPOSES,
        public=public,
        private=private if private is not None else public,
        access=MarketplaceMediaAccess(),
        **values,
    )


async def ready_photo(
    client: AsyncClient,
    user: User,
    drain: Callable[[], Awaitable[object]],
    data: bytes | None = None,
    purpose: str = "tour_photo",
) -> str:
    """A photo uploaded through the media API (proxy mode) and processed: its media_id."""
    data = image_bytes() if data is None else data
    created = await client.post(
        "/api/v1/media/uploads",
        headers=auth_headers(user),
        json={
            "purpose": purpose,
            "filename": "photo.jpg",
            "content_type": "image/jpeg",
            "size_bytes": len(data),
        },
    )
    assert created.status_code == 201, created.text
    sent = await client.put(
        created.json()["upload"]["url"], headers=auth_headers(user), content=data
    )
    assert sent.status_code == 202, sent.text
    await drain()
    media_id: str = created.json()["media_id"]
    return media_id


async def add_photo(
    client: AsyncClient,
    user: User,
    tour_id: object,
    drain: Callable[[], Awaitable[object]],
    data: bytes | None = None,
    **body: Any,
) -> Response:
    """Upload a photo, then add it to the tour, as the website does."""
    media_id = await ready_photo(client, user, drain, data)
    return await client.post(
        f"/api/v1/provider/tours/{tour_id}/images",
        headers=auth_headers(user),
        json={"media_id": media_id} | body,
    )


async def alerts_wait(session: AsyncSession, app: FastAPI, seconds: float) -> None:
    """So much time goes by for the pauses between alerts: the copy's own and the shared ones."""
    quiet = app.state.error_alerts._quiet_until
    quiet.update({kind: until - seconds for kind, until in quiet.items()})
    shorter = "expires_at = expires_at - make_interval(secs => :seconds)"
    await session.execute(
        text(f"UPDATE rate_limit_counters SET {shorter} WHERE key LIKE 'pause:%'"),  # noqa: S608
        {"seconds": seconds},
    )
    await session.commit()
