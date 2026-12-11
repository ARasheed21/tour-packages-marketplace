"""Keyset (cursor) pagination helpers. Cursors are opaque base64url-encoded JSON objects."""

import base64
import binascii
import json
from typing import Annotated, Any

from fastapi import Depends, Query
from pydantic import BaseModel

from app.core.errors import UnprocessableError

DEFAULT_LIMIT = 20
MAX_LIMIT = 100


def _invalid() -> UnprocessableError:
    return UnprocessableError("INVALID_CURSOR", "The pagination cursor is invalid.")


def encode_cursor(values: dict[str, Any]) -> str:
    raw = json.dumps(values, separators=(",", ":"), sort_keys=True, default=str).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> dict[str, Any]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode()))
    except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
        raise _invalid() from exc
    if not isinstance(data, dict):
        raise _invalid()
    return data


class PageInfo(BaseModel):
    limit: int
    next_cursor: str | None
    prev_cursor: None = None


class Page[T](BaseModel):
    items: list[T]
    page: PageInfo


class PageParams(BaseModel):
    limit: int
    cursor: str | None


def _page_params(
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> PageParams:
    return PageParams(limit=limit, cursor=cursor)


PageParamsDep = Annotated[PageParams, Depends(_page_params)]
