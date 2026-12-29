import os
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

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

os.environ.setdefault("CORS_ORIGINS", '["http://localhost:5173"]')
# Tests run the worker themselves (the drain fixture), never in the background.
os.environ.setdefault("NOTIFICATIONS_WORKER", "off")

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import delete, text, update  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings  # noqa: E402
from app.core.db import get_session  # noqa: E402
from app.core.email import FailoverEmailSender, ProviderHealth  # noqa: E402
from app.core.outbox import OutboxEvent  # noqa: E402
from app.integrations.search import search_context  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models_registry import SEARCH_TABLES  # noqa: E402
from app.modules.analytics.models import (  # noqa: E402
    AnalyticsCursor,
    AnalyticsDay,
    AnalyticsDrop,
    AnalyticsEvent,
    AnalyticsHistory,
    AnalyticsRollup,
    AnalyticsSalt,
)
from app.modules.announcements.models import Announcement  # noqa: E402
from app.modules.audit.models import AuditChain, AuditEvent  # noqa: E402
from app.modules.bookings.models import Booking  # noqa: E402
from app.modules.cancellation.models import CancellationPolicy  # noqa: E402
from app.modules.catalog.models import Category, Destination  # noqa: E402
from app.modules.gateway_admin.models import ApiKey, GatewayBlock, RateLimitCounter  # noqa: E402
from app.modules.media.models import Media  # noqa: E402
from app.modules.notifications.models import Notification, NotificationPreference  # noqa: E402
from app.modules.payments.models import (  # noqa: E402
    ExchangeRate,
    LedgerTransfer,
    Payment,
    PaymentCallback,
    Payout,
    PayoutCounter,
    PayoutDetails,
)
from app.modules.reviews.models import Review  # noqa: E402
from app.modules.settings.models import PlatformSetting  # noqa: E402
from app.modules.tours.models import Tour  # noqa: E402
from app.modules.users.models import User  # noqa: E402
from tests.contract.checks import check_documented  # noqa: E402
from tests.tracing import Spans, collect  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def migrated_db() -> str:
    """Run Alembic migrations against the test database once per test session."""
    url = get_settings().database_url
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.attributes["database_url"] = url
    cfg.attributes["configure_logger"] = False
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    return url


@pytest.fixture(scope="session")
async def engine(migrated_db: str) -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(migrated_db)
    yield eng
    await eng.dispose()


@pytest.fixture
async def db_session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """A session inside an outer transaction that is rolled back after the test.

    Code under test may call commit(); with create_savepoint it only releases a
    savepoint, so nothing persists between tests.
    """
    async with engine.connect() as conn:
        trans = await conn.begin()
        session = AsyncSession(
            bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False
        )
        try:
            yield session
        finally:
            await session.close()
            await trans.rollback()


async def allow_audit_changes(session: AsyncSession) -> None:
    """Let the rest of this transaction change audit events, which a trigger refuses."""
    await session.execute(text("SET LOCAL audit.maintenance = 'on'"))


async def allow_ledger_changes(session: AsyncSession) -> None:
    await session.execute(text("SET LOCAL ledger.maintenance = 'on'"))


STARTING_POLICIES = ("Flexible", "Moderate", "Strict")


async def _starting_policies_again(session: AsyncSession) -> None:
    """The policies that the migrations made, with Flexible as the default."""
    P = CancellationPolicy
    await session.execute(delete(P).where(P.name.not_in(STARTING_POLICIES)))
    await session.execute(update(P).values(is_default=False, is_active=True))
    await session.execute(update(P).where(P.name == "Flexible").values(is_default=True))


async def delete_everything(session: AsyncSession) -> None:
    await allow_audit_changes(session)
    await allow_ledger_changes(session)
    for model in (
        PaymentCallback,
        Payout,  # with its lines, which point at the payments and their earnings
        PayoutCounter,
        LedgerTransfer,
        PayoutDetails,
        Payment,  # its attempts, refunds and earnings go with it
        ExchangeRate,
        Review,
        Booking,
        Tour,
        Media,  # after the tours, whose photos point at it
        Category,
        Destination,
        AuditEvent,
        Notification,  # its deliveries and attempts go with it
        NotificationPreference,
        OutboxEvent,
        PlatformSetting,
        Announcement,
        GatewayBlock,
        RateLimitCounter,
        ApiKey,
        AnalyticsEvent,
        AnalyticsRollup,
        AnalyticsHistory,
        AnalyticsDay,
        AnalyticsSalt,
        AnalyticsCursor,
        AnalyticsDrop,
        User,
    ):
        await session.execute(delete(model))
    for table in (SEARCH_TABLES.entries, SEARCH_TABLES.answers, SEARCH_TABLES.usage):
        await session.execute(delete(table))
    await _starting_policies_again(session)
    await session.execute(
        update(AuditChain).values(
            head_seq=0, head_hash=None, anchor_seq=0, anchor_hash=None, sealed_at=None
        )
    )
    await session.commit()


@pytest.fixture
async def sessions(engine: AsyncEngine) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Real, separate connections that really commit: for tests about locks and races."""
    maker = async_sessionmaker(engine, expire_on_commit=False)
    yield maker
    async with maker() as s:
        await delete_everything(s)


@pytest.fixture
def media_root(tmp_path: Path) -> Path:
    return tmp_path / "media"


@pytest.fixture
def app(db_session: AsyncSession, media_root: Path) -> FastAPI:
    application = create_app(
        get_settings().model_copy(
            update={
                "media_root": str(media_root),
                "media_base_url": "http://test/media",
                "media_local_private_root": str(media_root.parent / "media-private"),
            }
        )
    )

    async def _override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    application.dependency_overrides[get_session] = _override_session
    # The worker sees the test's rows, and its writes roll back with them (Ruling 2).
    in_test = async_sessionmaker(
        bind=db_session.bind, join_transaction_mode="create_savepoint", expire_on_commit=False
    )
    application.state.worker.sessions = in_test
    # So does the search. The sentences it notes would stay otherwise.
    search = application.state.search
    application.state.search = search_context(
        application.state.settings, None, in_test, wake=search.wake
    )
    # So do the gateway's lookups of callers and API keys.
    authenticator = application.state.gateway.authenticator
    authenticator.users.sessions = in_test
    authenticator.keys.sessions = in_test
    return application


@pytest.fixture
def spans() -> Spans:
    return collect()


Drain = Callable[[], Awaitable[dict[str, int]]]


@pytest.fixture
def drain(app: FastAPI) -> Drain:
    """Run the app's worker until nothing is left to do, as the background task would."""

    async def _drain() -> dict[str, int]:
        result: dict[str, int] = await app.state.worker.drain(10)
        return result

    return _drain


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    # Every error any test sees through this client must be in the API documentation.
    hooks = {"response": [check_documented]}
    async with AsyncClient(transport=transport, base_url="http://test", event_hooks=hooks) as c:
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


class FakeEmailSender:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send(self, to: str, subject: str, body: str) -> None:
        self.sent.append((to, subject, body))


@pytest.fixture
def outbox(app: FastAPI) -> list[tuple[str, str, str]]:
    """Every email the app sends, directly or through notifications (after `drain`)."""
    sender = FakeEmailSender()
    failover = FailoverEmailSender([("fake", sender)], ProviderHealth())
    app.state.email_sender = failover
    app.state.delivery_step.sender = failover
    return sender.sent
