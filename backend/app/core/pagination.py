"""Keyset (cursor) pagination helpers. Cursors are opaque base64url-encoded JSON objects."""

import base64
import binascii
import json
import uuid
from collections.abc import Sequence
from typing import Annotated, Any, Protocol

from fastapi import Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from app.core.errors import UnprocessableError

DEFAULT_LIMIT = 20
MAX_LIMIT = 100


def invalid_cursor() -> UnprocessableError:
    return UnprocessableError("INVALID_CURSOR", "The pagination cursor is invalid.")


def encode_cursor(values: dict[str, Any]) -> str:
    raw = json.dumps(values, separators=(",", ":"), sort_keys=True, default=str).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> dict[str, Any]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode()))
    except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
        raise invalid_cursor() from exc
    if not isinstance(data, dict):
        raise invalid_cursor()
    return data


class _HasId(Protocol):
    @property
    def id(self) -> Any: ...


def id_from_cursor(cursor: str | None) -> uuid.UUID | None:
    """Read a cursor for lists that are ordered by id alone."""
    if not cursor:
        return None
    try:
        return uuid.UUID(str(decode_cursor(cursor)["id"]))
    except (KeyError, ValueError) as exc:
        raise invalid_cursor() from exc


def split_page[R: _HasId](rows: Sequence[R], limit: int) -> tuple[list[R], str | None]:
    """Turn `limit + 1` rows ordered by id into one page and the cursor for the next."""
    items = list(rows[:limit])
    more = len(rows) > limit
    return items, encode_cursor({"id": str(items[-1].id)}) if more else None


class PageInfo(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    limit: int
    next_cursor: str | None
    prev_cursor: None = None


class Page[T](BaseModel):
    items: list[T]
    page: PageInfo


class AdminPageInfo(PageInfo):
    total: Annotated[int, Field(description="Items matching the filters, on all pages together.")]


class AdminPage[T](BaseModel):
    items: list[T]
    page: AdminPageInfo


class PageParams(BaseModel):
    limit: int
    cursor: str | None


def _page_params(
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> PageParams:
    return PageParams(limit=limit, cursor=cursor)


PageParamsDep = Annotated[PageParams, Depends(_page_params)]
