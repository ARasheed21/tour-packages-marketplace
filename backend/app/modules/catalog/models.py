from enum import StrEnum

from sqlalchemy import CHAR, Enum, Index, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin, UUIDPkMixin


class CatalogStatus(StrEnum):
    active = "active"
    inactive = "inactive"


_status_enum = Enum(
    CatalogStatus, name="catalog_status", values_callable=lambda e: [m.value for m in e]
)


class Category(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "categories"

    name: Mapped[str] = mapped_column(String(80))
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[CatalogStatus] = mapped_column(_status_enum, default=CatalogStatus.active)

    __table_args__ = (Index("uq_categories_name_lower", func.lower(name), unique=True),)


class Destination(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "destinations"

    name: Mapped[str] = mapped_column(String(120))
    country_code: Mapped[str] = mapped_column(CHAR(2))
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[CatalogStatus] = mapped_column(_status_enum, default=CatalogStatus.active)

    __table_args__ = (
        Index(
            "ix_destinations_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
    )
