"""A bare FastAPI app with the gateway and nothing of the marketplace: the proof that the
package is reusable on its own."""

import asyncio
from typing import Any

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.gateway import (
    GatewayConfig,
    GatewayPorts,
    RateLimiter,
    install_gateway,
    native_telemetry_off,
)


def bare_app(
    config: GatewayConfig | None = None, ports: GatewayPorts | None = None, **kw: Any
) -> FastAPI:
    app = FastAPI(telemetry=native_telemetry_off)
    install_gateway(app, config or GatewayConfig(), ports, **kw)
    app.state.rate_limiter = RateLimiter()

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/v1/things")
    async def things() -> dict[str, str]:
        return {"ok": "yes"}

    @app.post("/api/v1/things")
    async def make_thing(body: dict[str, Any]) -> dict[str, Any]:
        return body

    @app.get("/api/v1/slow")
    async def slow(seconds: float = 0.5) -> dict[str, str]:
        await asyncio.sleep(seconds)
        return {"ok": "slow"}

    @app.get("/api/v1/boom")
    async def boom() -> None:
        raise RuntimeError("secret detail")

    return app


def client(app: FastAPI, address: str = "10.0.0.1") -> AsyncClient:
    transport = ASGITransport(app=app, client=(address, 1234), raise_app_exceptions=False)
    return AsyncClient(transport=transport, base_url="http://test")
