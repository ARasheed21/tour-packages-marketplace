import asyncio
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from functools import cache
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.events import EVENT_TYPES
from app.core.alerts import ErrorAlerts
from app.core.audit_context import AuditContextMiddleware
from app.core.clock import utc_now
from app.core.config import Settings, get_settings
from app.core.db import create_engine_from_settings, create_sessionmaker
from app.core.email import ProviderHealth, create_email_sender
from app.core.errors import ErrorEnvelope, register_exception_handlers
from app.core.logging import configure_logging
from app.core.metrics import Metrics
from app.core.middleware import (
    BodySizeLimitMiddleware,
    ClientIpMiddleware,
    SecurityHeadersMiddleware,
)
from app.core.openapi import install_openapi
from app.core.outbox import OutboxRelay, install_wakeup, oldest_pending_seconds
from app.core.rate_limit import RateLimiter
from app.core.request_id import RequestIdMiddleware
from app.core.storage import create_private_storage, create_storage, serve_private
from app.core.worker import Sessions, Worker
from app.integrations.audit import UserActorDirectory
from app.integrations.media import MarketplaceMediaAccess
from app.integrations.notifications import AdminProblemFanout, AnnouncementFanout, UserDirectory
from app.media_config import MAX_UPLOAD_BYTES, PURPOSES, STORAGE_BUDGET_BYTES
from app.modules.announcements.router import admin_router as announcements_admin_router
from app.modules.audit.router import admin_router as audit_admin_router
from app.modules.audit.service import record
from app.modules.auth.router import router as auth_router
from app.modules.bookings.closing import run_expiry_loop
from app.modules.bookings.router import admin_router as bookings_admin_router
from app.modules.bookings.router import provider_router as provider_bookings_router
from app.modules.bookings.router import traveler_router as bookings_router
from app.modules.catalog.router import admin_router as catalog_admin_router
from app.modules.catalog.router import public_router as catalog_public_router
from app.modules.events_admin.router import admin_router as events_admin_router
from app.modules.health.router import router as health_router
from app.modules.jobs.router import router as jobs_router
from app.modules.media.context import MediaContext
from app.modules.media.processing import MediaProcess
from app.modules.media.router import admin_router as media_admin_router
from app.modules.media.router import router as media_router
from app.modules.notifications.consumer import make_consumer
from app.modules.notifications.delivery import DeliveryStep, queue_depth
from app.modules.notifications.router import admin_router as notifications_admin_router
from app.modules.notifications.router import preferences_router
from app.modules.notifications.router import router as notifications_router
from app.modules.notifications.service import NotificationService
from app.modules.notifications.subscriptions import Subscriptions
from app.modules.notifications.templates import TemplateRegistry
from app.modules.providers.router import admin_router as providers_admin_router
from app.modules.providers.router import provider_router
from app.modules.reviews.router import admin_router as reviews_admin_router
from app.modules.reviews.router import public_router as reviews_public_router
from app.modules.reviews.router import traveler_router as reviews_router
from app.modules.settings.router import admin_router as settings_admin_router
from app.modules.tours.images import drop_removed_photo
from app.modules.tours.router import admin_router as tours_admin_router
from app.modules.tours.router import provider_router as provider_tours_router
from app.modules.tours.router import public_router as tours_public_router
from app.modules.users.router import admin_router as users_admin_router
from app.modules.users.router import router as users_router

API_PREFIX = "/api/v1"
# The proxy upload route takes a file as its body: the largest any purpose allows, plus a margin.
MEDIA_CONTENT_PATH = re.compile(r"^/api/v1/media/[^/]+/content$")
MEDIA_MAX_BODY = MAX_UPLOAD_BYTES + 65_536
NOTIFICATION_CONFIG = Path(__file__).resolve().parent / "notification_config"


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Close unanswered booking requests and run the notifications worker in the background."""
    interval = app.state.settings.booking_expiry_interval_seconds
    loop = (
        asyncio.create_task(run_expiry_loop(app.state.sessionmaker, interval))
        if interval > 0
        else None
    )
    worker = (
        asyncio.create_task(app.state.worker.run_forever(app.state.notification_wakeup))
        if app.state.settings.notifications_worker == "inline"
        else None
    )
    yield
    for task in (loop, worker):
        if task is not None:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
    await app.state.engine.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(
        title="Tour Packages Marketplace API",
        version="0.1.0",
        description="Marketplace for tour packages: travelers, providers and admins.",
        lifespan=_lifespan,
        responses={"default": {"model": ErrorEnvelope, "description": "Error"}},
    )
    app.state.settings = settings
    app.state.engine = create_engine_from_settings(settings)
    app.state.sessionmaker = create_sessionmaker(app.state.engine)
    app.state.metrics = Metrics()
    app.state.email_sender = create_email_sender(settings, ProviderHealth())
    app.state.error_alerts = ErrorAlerts(settings.alert_email, lambda: app.state.email_sender)
    app.state.rate_limiter = RateLimiter(enabled=settings.environment != "test")
    app.state.storage = create_storage(settings)
    app.state.private_storage = create_private_storage(settings)
    app.state.notification_wakeup = asyncio.Event()
    install_wakeup(app.state.notification_wakeup)
    app.state.media = MediaContext(
        purposes=PURPOSES,
        public=app.state.storage,
        private=app.state.private_storage,
        access=MarketplaceMediaAccess(),
        mode=settings.media_upload_mode_in_use,
        wake=app.state.notification_wakeup.set,
        api_prefix=API_PREFIX,
        budget_bytes=STORAGE_BUDGET_BYTES,
        audit=record,
        removed_hooks={"tour": drop_removed_photo},
    )
    app.state.audit_actors = UserActorDirectory()
    _install_notifications(app, settings)
    register_exception_handlers(app)
    # Starlette runs the last-added middleware first: RequestId wraps everything.
    app.add_middleware(BodySizeLimitMiddleware, limits=[(MEDIA_CONTENT_PATH, MEDIA_MAX_BODY)])
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID", "Idempotency-Key"],
        expose_headers=["X-Request-ID", "Retry-After"],
    )
    app.add_middleware(SecurityHeadersMiddleware, hsts=settings.hosted)
    app.add_middleware(AuditContextMiddleware)  # after ClientIp, which finds the address
    proxy_secret = settings.proxy_secret.get_secret_value() if settings.proxy_secret else None
    if settings.client_ip_header or proxy_secret:
        app.add_middleware(
            ClientIpMiddleware, header=settings.client_ip_header, proxy_secret=proxy_secret
        )
    app.add_middleware(
        RequestIdMiddleware, metrics=app.state.metrics, alerts=app.state.error_alerts
    )
    app.include_router(health_router)
    app.include_router(auth_router, prefix=API_PREFIX)
    app.include_router(users_router, prefix=API_PREFIX)
    app.include_router(catalog_public_router, prefix=API_PREFIX)
    app.include_router(catalog_admin_router, prefix=API_PREFIX)
    app.include_router(provider_router, prefix=API_PREFIX)
    app.include_router(providers_admin_router, prefix=API_PREFIX)
    app.include_router(tours_public_router, prefix=API_PREFIX)
    app.include_router(provider_tours_router, prefix=API_PREFIX)
    app.include_router(tours_admin_router, prefix=API_PREFIX)
    app.include_router(bookings_router, prefix=API_PREFIX)
    app.include_router(provider_bookings_router, prefix=API_PREFIX)
    app.include_router(bookings_admin_router, prefix=API_PREFIX)
    app.include_router(reviews_router, prefix=API_PREFIX)
    app.include_router(reviews_public_router, prefix=API_PREFIX)
    app.include_router(reviews_admin_router, prefix=API_PREFIX)
    app.include_router(users_admin_router, prefix=API_PREFIX)
    app.include_router(settings_admin_router, prefix=API_PREFIX)
    app.include_router(audit_admin_router, prefix=API_PREFIX)
    app.include_router(events_admin_router, prefix=API_PREFIX)
    app.include_router(announcements_admin_router, prefix=API_PREFIX)
    app.include_router(notifications_router, prefix=API_PREFIX)
    app.include_router(preferences_router, prefix=API_PREFIX)
    app.include_router(notifications_admin_router, prefix=API_PREFIX)
    app.include_router(media_router, prefix=API_PREFIX)
    app.include_router(media_admin_router, prefix=API_PREFIX)
    app.include_router(jobs_router)
    if not settings.s3_bucket:
        files = StaticFiles(directory=settings.media_root, check_dir=False)
        app.mount("/media", files, name="media")
        app.add_route("/media-private/{key:path}", serve_private, include_in_schema=False)
    install_openapi(app)
    return app


def _install_notifications(app: FastAPI, settings: Settings) -> None:
    """The outbox relay hands events to the notification service; the delivery step sends its
    emails. Both run in one worker. A broken template or rule stops the start here."""
    registry, subscriptions = _notification_config()
    directory = UserDirectory()

    def service(session: AsyncSession) -> NotificationService:
        return NotificationService(session, registry, directory, settings)

    app.state.notification_service = service
    app.state.notification_audit = record
    app.state.outbox_relay = OutboxRelay(metrics=app.state.metrics)
    consumer = make_consumer(subscriptions, service)
    for event_type in sorted(subscriptions.event_types):
        app.state.outbox_relay.subscribe(event_type, consumer)
    app.state.outbox_relay.subscribe("AnnouncementPublished", AnnouncementFanout(service))
    app.state.outbox_relay.subscribe("BookingProblemReported", AdminProblemFanout(service))
    app.state.delivery_step = DeliveryStep(
        app.state.email_sender,
        metrics=app.state.metrics,
        on_dead=app.state.error_alerts.deliveries_failing,
    )

    async def gauges(sessions: Sessions) -> None:
        async with sessions() as session:
            depth = await queue_depth(session)
            app.state.metrics.queues(depth, await oldest_pending_seconds(session, utc_now()))

    app.state.media_process = MediaProcess(app.state.media, metrics=app.state.metrics)
    app.state.worker = Worker(
        app.state.sessionmaker,
        [app.state.outbox_relay, app.state.delivery_step, app.state.media_process],
        after_drain=gauges,
    )


@cache
def _notification_config() -> tuple[TemplateRegistry, Subscriptions]:
    """Loaded once per process: the files do not change while it runs."""
    registry = TemplateRegistry.load(NOTIFICATION_CONFIG / "templates")
    subscriptions = Subscriptions.load(
        NOTIFICATION_CONFIG / "subscriptions.toml", registry, EVENT_TYPES
    )
    return registry, subscriptions
