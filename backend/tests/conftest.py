import os
from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel

os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("JWT_SECRET", "test-secret-that-is-at-least-32-bytes-long!")
os.environ.setdefault(
    "DATABASE_URL",
    os.environ.get("TEST_DATABASE_URL", "postgresql+asyncpg://tpm:tpm@localhost:5433/tpm_test"),
)

from app.main import create_app  # noqa: E402


@pytest.fixture
def app() -> FastAPI:
    return create_app()


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


class _EchoIn(BaseModel):
    value: str


@pytest.fixture
def app_with_echo_route(app: FastAPI) -> FastAPI:
    @app.post("/_test/echo")
    async def echo(body: _EchoIn) -> _EchoIn:
        return body

    return app


@pytest.fixture
def app_with_boom_route(app: FastAPI) -> FastAPI:
    @app.get("/_test/boom")
    async def boom() -> None:
        raise RuntimeError("secret internal detail")

    return app
