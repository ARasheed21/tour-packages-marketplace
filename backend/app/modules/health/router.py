import asyncio
import secrets

from fastapi import APIRouter, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.error_catalog import documents
from app.core.errors import AppError, NotFoundError, UnauthenticatedError
from app.core.metrics import Metrics
from app.gateway import GatewayError, RateLimitedError
from app.gateway.identity import InsufficientScope, authenticator_of, credentials_of

router = APIRouter(tags=["health"])


@router.get("/health")
async def health(request: Request) -> dict[str, str]:
    """`version` is the commit that runs, when the host says so. A release waits for it."""
    settings: Settings = request.app.state.settings
    return {"status": "ok"} | ({"version": settings.version} if settings.version else {})


@router.get("/ready", responses=documents("DB_UNAVAILABLE"))
async def ready(request: Request) -> dict[str, str]:
    engine: AsyncEngine = request.app.state.engine
    try:
        async with asyncio.timeout(2):
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
    except Exception as exc:
        raise AppError("DB_UNAVAILABLE", "Database is not reachable.", 503) from exc
    return {"status": "ready"}


@router.get("/metrics", include_in_schema=False)
async def get_metrics(request: Request) -> Response:
    """Open on a developer's machine. When hosted, it needs METRICS_TOKEN as a bearer token, or
    an API key with the metrics:read scope."""
    settings: Settings = request.app.state.settings
    found = credentials_of(request)
    if found is not None and found.scheme == "api_key":
        # An API key with the metrics:read scope, wherever the API runs.
        try:
            facts = await authenticator_of(request).check_api_key(request, found.value)
        except RateLimitedError:
            raise
        except GatewayError:
            raise UnauthenticatedError() from None
        if "metrics:read" not in facts.scopes:
            raise InsufficientScope()
    elif settings.metrics_token is not None:
        expected = f"Bearer {settings.metrics_token.get_secret_value()}"
        given = request.headers.get("Authorization", "")
        if not secrets.compare_digest(given.encode(), expected.encode()):
            raise UnauthenticatedError()
    elif settings.environment not in ("local", "test"):
        raise NotFoundError()
    metrics: Metrics = request.app.state.metrics
    return Response(metrics.render(), media_type=CONTENT_TYPE_LATEST)
