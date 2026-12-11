import base64

import pytest

from app.core.errors import UnprocessableError
from app.core.pagination import decode_cursor, encode_cursor


def test_cursor_round_trip() -> None:
    values = {"id": "01a2-x", "price": "12.50"}
    assert decode_cursor(encode_cursor(values)) == values


def test_garbage_cursor_is_invalid() -> None:
    with pytest.raises(UnprocessableError) as exc:
        decode_cursor("not-base64!!")
    assert exc.value.code == "INVALID_CURSOR"


def test_non_object_cursor_is_invalid() -> None:
    cursor = base64.urlsafe_b64encode(b"[1,2]").decode().rstrip("=")
    with pytest.raises(UnprocessableError) as exc:
        decode_cursor(cursor)
    assert exc.value.code == "INVALID_CURSOR"
