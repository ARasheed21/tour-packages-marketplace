import uuid
from typing import Annotated

from pydantic import StringConstraints, field_validator

from app.core.schemas import RequestModel, ResponseModel
from app.core.slugs import MAX_SLUG_LENGTH, SLUG_PATTERN
from app.modules.catalog.models import CatalogStatus

Slug = Annotated[str, StringConstraints(pattern=SLUG_PATTERN, max_length=MAX_SLUG_LENGTH)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
CategoryName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
DestinationName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]
CountryCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]


class _NotNull(RequestModel):
    @field_validator("name", "slug", "status", "country_code", mode="before", check_fields=False)
    @classmethod
    def _not_null(cls, v: object) -> object:
        if v is None:
            raise ValueError("cannot be null")
        return v


def _upper(v: object) -> object:
    return v.strip().upper() if isinstance(v, str) else v


class CategoryOut(ResponseModel):
    id: uuid.UUID
    name: str
    slug: str
    description: str | None
    status: CatalogStatus


class CategoryCreate(RequestModel):
    name: CategoryName
    slug: Slug | None = None
    description: Description | None = None


class CategoryUpdate(_NotNull):
    name: CategoryName | None = None
    slug: Slug | None = None
    description: Description | None = None
    status: CatalogStatus | None = None


class DestinationOut(ResponseModel):
    id: uuid.UUID
    name: str
    country_code: str
    slug: str
    description: str | None
    status: CatalogStatus


class DestinationCreate(RequestModel):
    name: DestinationName
    country_code: CountryCode
    slug: Slug | None = None
    description: Description | None = None

    _norm_country = field_validator("country_code", mode="before")(_upper)


class DestinationUpdate(_NotNull):
    name: DestinationName | None = None
    country_code: CountryCode | None = None
    slug: Slug | None = None
    description: Description | None = None
    status: CatalogStatus | None = None

    @field_validator("country_code", mode="before")
    @classmethod
    def _norm_country(cls, v: object) -> object:
        if v is None:
            raise ValueError("cannot be null")
        return _upper(v)
