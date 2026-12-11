"""Import every module's models so Alembic autogenerate and mappers see them."""

from app.core.db import Base

__all__ = ["Base"]
