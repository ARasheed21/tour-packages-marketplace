from app.core.config import get_settings
from app.core.security import create_access_token
from app.modules.users.models import User


def auth_headers(user: User) -> dict[str, str]:
    token = create_access_token(user.id, user.role, settings=get_settings())
    return {"Authorization": f"Bearer {token}"}


def refresh_cookie_from(set_cookie: str) -> str:
    """Extract the raw refresh token value from a Set-Cookie header."""
    first = set_cookie.split(";", 1)[0]
    name, _, value = first.partition("=")
    assert name.strip() == "refresh_token", set_cookie
    return value.strip().strip('"')
