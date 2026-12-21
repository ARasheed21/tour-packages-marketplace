import pytest
from httpx import ASGITransport, AsyncClient
from starlette.types import Receive, Scope, Send

from app.gateway import ClientAddress as ClientIpMiddleware


async def _seen(headers: list[tuple[str, str]]) -> str:
    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": scope["client"][0].encode()})

    transport = ASGITransport(
        app=ClientIpMiddleware(app, "CF-Connecting-IP"), client=("10.0.0.1", 1)
    )
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        return (await client.get("/", headers=headers)).text


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ([("cf-connecting-ip", "203.0.113.7")], "203.0.113.7"),
        ([("cf-connecting-ip", "2001:db8::1")], "2001:db8::1"),
        ([], "10.0.0.1"),
        ([("cf-connecting-ip", "nonsense")], "10.0.0.1"),
        ([("cf-connecting-ip", "1.1.1.1"), ("cf-connecting-ip", "2.2.2.2")], "10.0.0.1"),
        ([("x-forwarded-for", "6.6.6.6")], "10.0.0.1"),
    ],
)
async def test_client_address(headers: list[tuple[str, str]], expected: str) -> None:
    assert await _seen(headers) == expected


SECRET = "a-long-enough-secret-for-the-website-proxy"


async def _seen_by_proxy_rules(headers: list[tuple[str, str]], header: str | None) -> str:
    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": scope["client"][0].encode()})

    transport = ASGITransport(
        app=ClientIpMiddleware(app, header, proxy_secret=SECRET), client=("10.0.0.1", 1)
    )
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        return (await client.get("/", headers=headers)).text


VISITOR = ("x-visitor-ip", "203.0.113.7")
HOST = ("x-real-ip", "198.51.100.1")  # what Railway writes: the address of whoever called it


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ([("x-proxy-secret", SECRET), VISITOR, HOST], "203.0.113.7"),
        # Anyone can call the API directly and make an address up. Only the website has the secret.
        ([VISITOR, HOST], "198.51.100.1"),
        ([("x-proxy-secret", "wrong"), VISITOR, HOST], "198.51.100.1"),
        ([("x-proxy-secret", "caf\u00e9"), VISITOR, HOST], "198.51.100.1"),
        ([("x-proxy-secret", SECRET), ("x-proxy-secret", "x"), VISITOR, HOST], "198.51.100.1"),
        ([("x-proxy-secret", SECRET), ("x-visitor-ip", "nonsense"), HOST], "198.51.100.1"),
        ([("x-proxy-secret", SECRET), HOST], "198.51.100.1"),
    ],
)
async def test_visitor_address_from_the_website(
    headers: list[tuple[str, str]], expected: str
) -> None:
    raw = [(k, v.encode("latin-1")) for k, v in headers]
    assert await _seen_by_proxy_rules(raw, "x-real-ip") == expected  # type: ignore[arg-type]


async def test_visitor_address_without_a_host_header() -> None:
    assert await _seen_by_proxy_rules([("x-proxy-secret", SECRET), VISITOR], None) == "203.0.113.7"
    assert await _seen_by_proxy_rules([VISITOR, HOST], None) == "10.0.0.1"
