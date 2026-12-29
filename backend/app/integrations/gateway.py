"""The marketplace side of the gateway (GW§5): its settings, who a caller is, the block list
and the cleanup of the gateway's tables."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

import structlog
from sqlalchemy import and_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.security import key_ring
from app.core.worker import Sessions
from app.gateway import (
    GatewayConfig,
    GatewayMetrics,
    PostgresStore,
    ResilientClient,
    RetryPolicy,
    SqlIdempotencyStore,
    Turnstile,
)
from app.gateway.config import DefaultLimits
from app.gateway.identity import ApiKeyFacts, Authenticator, GoogleKeys, GoogleVerifier
from app.gateway.ports import UserFacts
from app.media_config import MAX_UPLOAD_BYTES
from app.modules.auth.models import AuthSession
from app.modules.gateway_admin.models import ApiKey
from app.modules.gateway_admin.service import active_networks, add_automatic_block, delete_expired
from app.modules.users.models import ApprovalStatus, User

log = structlog.get_logger()

API_PREFIX = "/api/v1"
# The proxy upload route takes a file as its body: the largest any purpose allows, plus a margin.
MEDIA_CONTENT_PATH = r"^/api/v1/media/[^/]+/content$"
MEDIA_MAX_BODY = MAX_UPLOAD_BYTES + 65_536
# A batch of analytics events. Anyone may send them, so they are small.
ANALYTICS_PATH = rf"^{API_PREFIX}/analytics/events$"
ANALYTICS_MAX_BODY = 16_384
# One error of a browser, also from anyone.
WEBSITE_ERRORS_PATH = rf"^{API_PREFIX}/website-errors$"
WEBSITE_ERRORS_MAX_BODY = 2_048
# The payment company's signed messages. frontend/worker/edge/config.ts has the same.
PAYMENT_CALLBACK_PATH = f"{API_PREFIX}/payments/callbacks/paymob"
PAYMENT_CALLBACK_MAX_BODY = 65_536


def gateway_config(settings: Settings) -> GatewayConfig:
    return GatewayConfig(
        hosted=settings.hosted,
        edge_secrets=tuple(settings.edge_secret_ring),
        client_ip_header=settings.client_ip_header,
        allowed_hosts=tuple(settings.allowed_hosts),
        origin_lock=settings.origin_lock_in_use,
        cors_origins=tuple(settings.cors_origins),
        body_limits=(
            (MEDIA_CONTENT_PATH, MEDIA_MAX_BODY),
            (ANALYTICS_PATH, ANALYTICS_MAX_BODY),
            (WEBSITE_ERRORS_PATH, WEBSITE_ERRORS_MAX_BODY),
            (rf"^{PAYMENT_CALLBACK_PATH}$", PAYMENT_CALLBACK_MAX_BODY),
        ),
        block_exempt=(PAYMENT_CALLBACK_PATH,),
        max_in_flight=settings.max_in_flight,
        request_budget_seconds=settings.request_budget_seconds,
        default_limits=DefaultLimits(),
    )


def authenticator(settings: Settings, sessions: async_sessionmaker[AsyncSession]) -> Authenticator:
    return Authenticator(
        key_ring(settings), users=MarketplaceUsers(sessions), keys=SqlApiKeyStore(sessions)
    )


def google_verifier(settings: Settings, metrics: GatewayMetrics | None) -> GoogleVerifier | None:
    if not settings.google_client_id:
        return None
    client = ResilientClient("google.jwks", timeout=5.0, metrics=metrics)
    return GoogleVerifier(settings.google_client_id, GoogleKeys(client))


def human_check_service(settings: Settings, metrics: GatewayMetrics | None) -> Turnstile | None:
    if settings.turnstile_secret is None:
        return None
    client = ResilientClient(
        "turnstile", timeout=4.0, retry=RetryPolicy(attempts=1), metrics=metrics
    )
    return Turnstile(settings.turnstile_secret.get_secret_value(), client, metrics)


def user_facts(user: User, session: AuthSession | None, session_id: UUID | None) -> UserFacts:
    """What the gateway checks about a signed-in caller, from the rows."""
    active = None
    if session_id is not None:
        now = utc_now()
        active = (
            session is not None
            and session.user_id == user.id
            and session.revoked_at is None
            and session.expires_at > now
        )
    profile = user.provider_profile
    return UserFacts(
        id=user.id,
        role=user.role.value,
        status=user.status.value,
        token_version=user.token_version,
        approved=profile.approval_status is ApprovalStatus.approved if profile else None,
        session_active=active,
        session_method=session.auth_method if session is not None else None,
    )


async def load_caller(
    db: AsyncSession, subject: UUID, session_id: UUID | None
) -> tuple[User, AuthSession | None] | None:
    """The user and the session a token names, in one query."""
    if session_id is None:
        user = await db.get(User, subject)
        return (user, None) if user is not None else None
    stmt = (
        select(User, AuthSession)
        .outerjoin(AuthSession, and_(AuthSession.id == session_id, AuthSession.user_id == User.id))
        .where(User.id == subject)
    )
    row = (await db.execute(stmt)).first()
    return (row[0], row[1]) if row is not None else None


class MarketplaceUsers:
    """PrincipalLoader for routes that need only the Principal (with their own short session)."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    async def load_user(self, subject: UUID, session_id: UUID | None) -> UserFacts | None:
        async with self.sessions() as db:
            found = await load_caller(db, subject, session_id)
        return user_facts(found[0], found[1], session_id) if found else None


class SqlApiKeyStore:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    async def find(self, prefix: str) -> ApiKeyFacts | None:
        async with self.sessions() as db:
            key = (await db.scalars(select(ApiKey).where(ApiKey.prefix == prefix))).first()
        if key is None:
            return None
        return ApiKeyFacts(
            id=key.id,
            prefix=key.prefix,
            key_hash=key.key_hash,
            scopes=frozenset(key.scopes),
            expires_at=key.expires_at,
            revoked_at=key.revoked_at,
            rate_per_minute=key.rate_per_minute,
        )

    async def touch(self, key_id: UUID, at: datetime) -> None:
        try:
            async with self.sessions() as db:
                await db.execute(update(ApiKey).where(ApiKey.id == key_id).values(last_used_at=at))
                await db.commit()
        except Exception as exc:  # a missed "last used" must not refuse the call
            log.warning("api_key_touch_failed", error=type(exc).__name__)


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
