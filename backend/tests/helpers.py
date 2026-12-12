from io import BytesIO
from typing import Any

from PIL import Image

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
