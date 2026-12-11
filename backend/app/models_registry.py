"""Import every module's models so Alembic autogenerate and mappers see them."""

from app.core.db import Base
from app.modules.auth import models as auth_models
from app.modules.users import models as users_models

__all__ = ["Base", "auth_models", "users_models"]
