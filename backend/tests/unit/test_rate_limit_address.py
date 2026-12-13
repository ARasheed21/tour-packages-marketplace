import pytest
from starlette.requests import Request

from app.core.rate_limit import client_ip


def _request(address: str | None) -> Request:
    return Request(
        {"type": "http", "headers": [], "client": (address, 1) if address is not None else None}
    )


@pytest.mark.parametrize(
    ("address", "counted_as"),
    [
        ("203.0.113.7", "203.0.113.7"),
        # One home or phone has a whole /64, so each address in it is the same visitor.
        ("2001:db8:1:2::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:2:ffff:abcd:1:9", "2001:db8:1:2::/64"),
        ("2001:db8:1:3::1", "2001:db8:1:3::/64"),
        # An IPv4 visitor written the IPv6 way. Without this all of them would share one /64.
        ("::ffff:203.0.113.7", "203.0.113.7"),
        ("testclient", "testclient"),
        (None, "unknown"),
    ],
)
def test_who_a_limit_counts(address: str | None, counted_as: str) -> None:
    assert client_ip(_request(address)) == counted_as
