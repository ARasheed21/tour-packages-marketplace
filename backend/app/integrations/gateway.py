"""The marketplace side of the gateway (GW§5): its settings, who a caller is, the block list
and the cleanup of the gateway's tables."""

from collections.abc import Sequence
from datetime import datetime

import jwt
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.requests import Request

from app.core.config import Settings
from app.core.worker import Sessions
from app.gateway import GatewayConfig, PostgresStore, SqlIdempotencyStore
from app.gateway.config import DefaultLimits
from app.media_config import MAX_UPLOAD_BYTES
from app.modules.gateway_admin.service import active_networks, add_automatic_block, delete_expired

API_PREFIX = "/api/v1"
# The proxy upload route takes a file as its body: the largest any purpose allows, plus a margin.
MEDIA_CONTENT_PATH = r"^/api/v1/media/[^/]+/content$"
MEDIA_MAX_BODY = MAX_UPLOAD_BYTES + 65_536


def gateway_config(settings: Settings) -> GatewayConfig:
    return GatewayConfig(
        hosted=settings.hosted,
        edge_secrets=tuple(settings.edge_secret_ring),
        client_ip_header=settings.client_ip_header,
        allowed_hosts=tuple(settings.allowed_hosts),
        origin_lock=settings.origin_lock_in_use,
        cors_origins=tuple(settings.cors_origins),
        body_limits=((MEDIA_CONTENT_PATH, MEDIA_MAX_BODY),),
        max_in_flight=settings.max_in_flight,
        request_budget_seconds=settings.request_budget_seconds,
        default_limits=DefaultLimits(),
    )


def principal_key(settings: Settings) -> "PrincipalFromToken":
    return PrincipalFromToken(settings.jwt_secret.get_secret_value())


class PrincipalFromToken:
    """The user id of a valid access token, without a database read: enough to count limits
    and keep idempotency records apart. Routes still check the user properly."""

    def __init__(self, secret: str) -> None:
        self.secret = secret

    def __call__(self, request: Request) -> str | None:
        header = request.headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token:
            return None
        try:
            claims = jwt.decode(
                token,
                self.secret,
                algorithms=["HS256"],
                options={"require": ["exp", "sub", "type"]},
            )
        except jwt.PyJWTError:
            return None
        sub = claims.get("sub")
        return str(sub) if claims.get("type") == "access" and isinstance(sub, str) else None


class SqlBlockListSource:
    """Reads and writes `gateway_blocks` with its own short sessions."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    async def networks(self) -> Sequence[str]:
        async with self.sessions() as session:
            return await active_networks(session)

    async def add_temporary(self, network: str, reason: str, until: datetime) -> None:
        async with self.sessions() as session:
            await add_automatic_block(session, network, reason, until)


def idempotency_store(sessions: async_sessionmaker[AsyncSession]) -> SqlIdempotencyStore:
    return SqlIdempotencyStore(sessions)


async def cleanup_gateway_tables(sessions: Sessions) -> dict[str, int]:
    """The tick's idempotency_cleanup job: expired records, counters and blocks. Counts only
    what it removed, so a quiet tick's answer stays the same."""
    records = await SqlIdempotencyStore(sessions).cleanup()
    counters = await PostgresStore(sessions).cleanup()
    async with sessions() as session:
        blocks = await delete_expired(session)
        await session.commit()
    done = {
        "idempotency_records_deleted": records,
        "rate_limit_counters_deleted": counters,
        "gateway_blocks_expired": blocks,
    }
    return {name: count for name, count in done.items() if count}
