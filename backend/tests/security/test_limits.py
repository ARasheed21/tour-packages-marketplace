import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from app import rate_policies
from app.core.config import get_settings
from app.gateway import RateLimiter
from app.main import create_app
from tests.factories import make_user
from tests.helpers import auth_headers


@pytest.fixture
def enable_rate_limits(app: FastAPI) -> None:
    app.state.rate_limiter = RateLimiter(enabled=True)


async def test_sixth_login_attempt_is_rate_limited(
    client: AsyncClient, enable_rate_limits: None
) -> None:
    body = {"email": "ghost@example.com", "password": "whatever1"}
    for _ in range(5):
        assert (await client.post("/api/v1/auth/login", json=body)).status_code == 401
    r = await client.post("/api/v1/auth/login", json=body)
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "RATE_LIMITED"
    assert int(r.headers["Retry-After"]) > 0


async def test_login_limit_is_per_email(client: AsyncClient, enable_rate_limits: None) -> None:
    for _ in range(5):
        await client.post("/api/v1/auth/login", json={"email": "a@x.com", "password": "whatever1"})
    r = await client.post("/api/v1/auth/login", json={"email": "b@x.com", "password": "whatever1"})
    assert r.status_code == 401


async def test_forgot_password_limit(client: AsyncClient, enable_rate_limits: None) -> None:
    for _ in range(3):
        r = await client.post("/api/v1/auth/forgot-password", json={"email": "a@x.com"})
        assert r.status_code == 202
    r = await client.post("/api/v1/auth/forgot-password", json={"email": "a@x.com"})
    assert r.status_code == 429


async def test_one_address_asks_for_few_reset_codes_a_day(
    app: FastAPI, client: AsyncClient, enable_rate_limits: None
) -> None:
    policy = rate_policies.FORGOT_PASSWORD_PER_DAY
    assert (policy.limits, policy.auto_block) == ("20/day", False)
    route = "/api/v1/auth/forgot-password"
    # The limit per minute comes first, so use the day up directly.
    for _ in range(20):
        await app.state.rate_limiter.hit(policy, "127.0.0.1")
    assert (await client.post(route, json={"email": "a@x.com"})).status_code == 429


async def test_booking_limit_is_per_user(
    client: AsyncClient, db_session: AsyncSession, enable_rate_limits: None
) -> None:
    missing = "01a26690-0000-7000-8000-000000000000"
    body = {
        "tour_id": missing,
        "tour_date_id": missing,
        "number_of_travelers": 1,
        "contact_name": "A",
        "contact_email": "a@example.com",
    }
    first, second = await make_user(db_session), await make_user(db_session)
    for _ in range(10):
        r = await client.post("/api/v1/bookings", json=body, headers=auth_headers(first))
        assert r.status_code == 404
    r = await client.post("/api/v1/bookings", json=body, headers=auth_headers(first))
    assert r.status_code == 429
    r = await client.post("/api/v1/bookings", json=body, headers=auth_headers(second))
    assert r.status_code == 404


async def test_limits_disabled_by_default_in_tests(client: AsyncClient) -> None:
    for _ in range(7):
        r = await client.post(
            "/api/v1/auth/login", json={"email": "a@x.com", "password": "whatever1"}
        )
        assert r.status_code == 401


async def test_oversized_json_body_is_413(client: AsyncClient) -> None:
    big = b'{"name": "' + b"x" * (2 * 1024 * 1024) + b'"}'
    r = await client.post(
        "/api/v1/auth/register", content=big, headers={"Content-Type": "application/json"}
    )
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"
    assert r.json()["error"]["request_id"] == r.headers["X-Request-ID"]


async def test_oversized_streamed_body_without_length_is_413(client: AsyncClient) -> None:
    async def chunks():  # type: ignore[no-untyped-def]
        for _ in range(3):
            yield b"x" * (512 * 1024)

    r = await client.post(
        "/api/v1/auth/register", content=chunks(), headers={"Content-Type": "application/json"}
    )
    assert r.status_code == 413


async def test_security_headers_present(client: AsyncClient) -> None:
    r = await client.get("/health")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["Referrer-Policy"] == "no-referrer"


async def test_cors_allows_configured_origin(client: AsyncClient) -> None:
    headers = {
        "Origin": "http://localhost:5173",
        "Access-Control-Request-Method": "POST",
    }
    r = await client.options("/api/v1/auth/login", headers=headers)
    assert r.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert r.headers.get("access-control-allow-credentials") == "true"


async def test_cors_rejects_unknown_origin(client: AsyncClient) -> None:
    headers = {"Origin": "http://evil.test", "Access-Control-Request-Method": "POST"}
    r = await client.options("/api/v1/auth/login", headers=headers)
    assert "access-control-allow-origin" not in r.headers


async def test_login_limit_per_email_ignores_ip(
    client: AsyncClient, enable_rate_limits: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rotating source IPs must not allow unlimited guessing against one account."""
    from itertools import count

    import app.modules.auth.router as auth_router

    ips = count()
    monkeypatch.setattr(auth_router, "client_ip", lambda _request: f"10.0.0.{next(ips)}")
    body = {"email": "victim@example.com", "password": "whatever1"}
    for _ in range(10):
        assert (await client.post("/api/v1/auth/login", json=body)).status_code == 401
    r = await client.post("/api/v1/auth/login", json=body)
    assert r.status_code == 429


async def test_nobody_can_flood_an_inbox(
    app: FastAPI,
    db_session: AsyncSession,
    enable_rate_limits: None,
    outbox: list[tuple[str, str, str]],
) -> None:
    await make_user(db_session, email="sara@example.com")
    for i in range(8):
        transport = ASGITransport(app=app, client=(f"10.0.0.{i}", 1))
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            r = await c.post("/api/v1/auth/forgot-password", json={"email": "Sara@example.com"})
        assert (r.status_code, r.json()) == (202, {"status": "accepted"})
    assert len(outbox) == 5


async def test_visitors_of_the_website_have_their_own_limits() -> None:
    """They all arrive from the website's server. An empty body is refused, but counted."""
    secret = "a-long-enough-secret-for-the-website-proxy"
    settings = get_settings().model_copy(update={"proxy_secret": SecretStr(secret)})
    app = create_app(settings)
    app.state.rate_limiter = RateLimiter(enabled=True)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:

        async def register(**headers: str) -> int:
            sent = {k.replace("_", "-"): v for k, v in headers.items()}
            return (await client.post("/api/v1/auth/register", json={}, headers=sent)).status_code

        for _ in range(5):
            assert await register(x_proxy_secret=secret, x_visitor_ip="203.0.113.1") == 422
        assert await register(x_proxy_secret=secret, x_visitor_ip="203.0.113.1") == 429
        assert await register(x_proxy_secret=secret, x_visitor_ip="203.0.113.2") == 422
        # Someone calling the API directly cannot get a fresh limit by making addresses up.
        codes = [await register(x_visitor_ip=f"203.0.113.{n}") for n in range(10, 16)]
        assert codes == [422] * 5 + [429]
    await app.state.engine.dispose()
