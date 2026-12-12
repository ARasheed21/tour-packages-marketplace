import pytest
from httpx import ASGITransport, AsyncClient
from starlette.types import Receive, Scope, Send

from app.core.middleware import ClientIpMiddleware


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
