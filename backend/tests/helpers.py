from app.core.config import get_settings
from app.core.security import create_access_token
from app.modules.users.models import User


def auth_headers(user: User) -> dict[str, str]:
    token = create_access_token(user.id, user.role, settings=get_settings())
    return {"Authorization": f"Bearer {token}"}
