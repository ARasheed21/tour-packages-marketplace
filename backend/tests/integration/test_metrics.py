import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from app.core.config import get_settings
from app.main import create_app


async def test_metrics_count_requests_by_route(client: AsyncClient) -> None:
    for tour_id in ("7", "8"):
        await client.get(f"/api/v1/tours/{tour_id}")
    await client.get("/no/such/page")
    await client.request("BREW", "/health")
    text = (await client.get("/metrics")).text
    labels = 'method="GET",route="/api/v1/tours/{tour_id}",status="422"'
    assert f"http_requests_total{{{labels}}} 2.0" in text
    assert 'http_requests_total{method="GET",route="unmatched",status="404"} 1.0' in text
    assert "http_request_duration_seconds_bucket" in text
    # Made-up methods and paths must not create new time series.
    assert "BREW" not in text and "/no/such/page" not in text
    assert "/metrics" not in (await client.get("/openapi.json")).text


@pytest.mark.parametrize("environment", ["staging", "production"])
async def test_metrics_are_private_when_hosted(environment: str) -> None:
    async def get(token: str | None, **headers: str) -> int:
        settings = get_settings().model_copy(
            update={
                "environment": environment,
                "metrics_token": SecretStr(token) if token else None,
            }
        )
        transport = ASGITransport(app=create_app(settings))
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            return (await c.get("/metrics", headers=headers)).status_code

    assert await get(None) == 404
    assert await get("s3cret") == 401
    assert await get("s3cret", Authorization="Bearer wrong") == 401
    assert await get("s3cret", Authorization="Bearer s3cret") == 200


async def test_routes_are_known_behind_a_proxy() -> None:
    settings = get_settings().model_copy(update={"client_ip_header": "cf-connecting-ip"})
    transport = ASGITransport(app=create_app(settings))
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        await c.get("/health", headers={"cf-connecting-ip": "203.0.113.7"})
        text = (await c.get("/metrics")).text
    assert 'http_requests_total{method="GET",route="/health",status="200"} 1.0' in text
