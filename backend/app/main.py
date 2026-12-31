import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from functools import cache
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI
from fastapi.staticfiles import StaticFiles
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.events import EVENT_TYPES
from app.core import telemetry
from app.core.alerts import ErrorAlerts, Problem
from app.core.api_docs import install_api_docs
from app.core.audit_context import AuditContextMiddleware
from app.core.clock import utc_now
from app.core.config import Settings, get_settings
from app.core.db import create_counts_engine, create_engine_from_settings, create_sessionmaker
from app.core.email import ProviderHealth, create_email_sender
from app.core.errors import ErrorEnvelope, register_exception_handlers
from app.core.logging import configure_logging
from app.core.metrics import Metrics
from app.core.openapi import install_openapi
from app.core.outbox import MAX_EVENT_ATTEMPTS, OutboxRelay, install_wakeup, oldest_pending
from app.core.storage import create_private_storage, create_storage, serve_private
from app.core.worker import MAX_ERRORS_IN_A_ROW, Sessions, Worker
from app.gateway import (
    GatewayPorts,
    PostgresStore,
    RateLimiter,
    default_limits,
    install_gateway,
    native_telemetry_off,
)
from app.integrations.analytics import (
    BOOKING_EVENTS,
    analytics_context,
    booking_event,
    own_business,
    whole_site,
)
from app.integrations.audit import UserActorDirectory
from app.integrations.gateway import (
    API_PREFIX,
    MEDIA_CONTENT_PATH,
    PAYMENT_CALLBACK_PATH,
    SqlBlockListSource,
    authenticator,
    gateway_config,
    google_verifier,
    human_check_service,
    idempotency_store,
)
from app.integrations.media import MarketplaceMediaAccess
from app.integrations.notifications import (
    AdminPayoutFanout,
    AdminProblemFanout,
    AnnouncementFanout,
    UserDirectory,
)
from app.integrations.payments import (
    booking_payments_admin_router,
    booking_payments_router,
    earnings_admin_router,
    earnings_router,
    look_after_payments,
    payments_context,
)
from app.integrations.payouts import drop_removed_proof, payouts_admin_router, payouts_router
from app.integrations.search import TourApprovedIndexer, search_context
from app.media_config import PURPOSES, STORAGE_BUDGET_BYTES
from app.modules.analytics.router import admin_router as analytics_admin_router
from app.modules.analytics.router import report_router
from app.modules.analytics.router import router as analytics_router
from app.modules.analytics.subscriber import AnalyticsSubscriber
from app.modules.announcements.router import admin_router as announcements_admin_router
from app.modules.audit.router import admin_router as audit_admin_router
from app.modules.audit.service import record
from app.modules.auth.router import router as auth_router
from app.modules.bookings.closing import run_expiry_loop
from app.modules.bookings.router import admin_router as bookings_admin_router
from app.modules.bookings.router import provider_router as provider_bookings_router
from app.modules.bookings.router import traveler_router as bookings_router
from app.modules.cancellation.router import admin_router as cancellation_admin_router
from app.modules.cancellation.router import router as cancellation_router
from app.modules.catalog.router import admin_router as catalog_admin_router
from app.modules.catalog.router import public_router as catalog_public_router
from app.modules.events_admin.router import admin_router as events_admin_router
from app.modules.gateway_admin.router import admin_router as gateway_admin_router
from app.modules.gateway_admin.router import edge_router
from app.modules.gateway_admin.router import keys_router as api_keys_router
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
from app.modules.payments.fake_page import router as fake_payment_page
from app.modules.payments.refund_step import RefundStep
from app.modules.payments.router import admin_router as payments_admin_router
from app.modules.payments.router import callback_router as payment_callback_router
from app.modules.payments.router import refunds_router
from app.modules.pricing.router import admin_router as pricing_admin_router
from app.modules.pricing.router import provider_router as provider_pricing_router
from app.modules.providers.logos import drop_removed_logo
from app.modules.providers.router import admin_router as providers_admin_router
from app.modules.providers.router import provider_router
from app.modules.reviews.router import admin_router as reviews_admin_router
from app.modules.reviews.router import public_router as reviews_public_router
from app.modules.reviews.router import traveler_router as reviews_router
from app.modules.settings.router import admin_router as settings_admin_router
from app.modules.tour_search.router import admin_router as tour_search_admin_router
from app.modules.tour_search.router import router as tour_search_router
from app.modules.tours.images import drop_removed_photo
from app.modules.tours.router import admin_router as tours_admin_router
from app.modules.tours.router import features_router as tour_features_router
from app.modules.tours.router import provider_router as provider_tours_router
from app.modules.tours.router import public_router as tours_public_router
from app.modules.users.router import admin_router as users_admin_router
from app.modules.users.router import router as users_router
from app.modules.website_errors.router import router as website_errors_router

NOTIFICATION_CONFIG = Path(__file__).resolve().parent / "notification_config"


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Close unanswered booking requests and run the notifications worker in the background."""
    interval = app.state.settings.booking_expiry_interval_seconds
    loop = (
        asyncio.create_task(
            run_expiry_loop(
                app.state.sessionmaker,
                interval,
                lambda: look_after_payments(app.state.sessionmaker, app.state.payments),
                app.state.error_alerts.background,
            )
        )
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
    await app.state.delivery_step.finish()  # also those that a cancelled request began
    await app.state.engine.dispose()
    if app.state.counts_engine is not None:
        await app.state.counts_engine.dispose()
    await telemetry.stop()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    telemetry.start(settings)
    app = FastAPI(
        title="Tour Packages Marketplace API",
        version="0.1.0",
        description="Marketplace for tour packages: travelers, providers and admins.",
        lifespan=_lifespan,
        docs_url=None,  # our own page: app/core/api_docs.py
        redoc_url=None,
        responses={"default": {"model": ErrorEnvelope, "description": "Error"}},
        # FastAPI's own would send exception messages. Ours: app/gateway/tracing.py.
        telemetry=native_telemetry_off,
    )
    app.state.settings = settings
    app.state.engine = create_engine_from_settings(settings)
    app.state.sessionmaker = create_sessionmaker(app.state.engine)
    app.state.metrics = Metrics(version=settings.version)
    app.state.email_sender = create_email_sender(settings, ProviderHealth(), app.state.metrics)
    app.state.error_alerts = ErrorAlerts(
        settings.alert_email,
        lambda: app.state.email_sender,
        lambda: app.state.worker.sessions,
    )
    app.state.counts_engine = None
    store = None
    engines = [app.state.engine]
    if settings.rate_limit_store == "postgres":
        app.state.counts_engine = create_counts_engine(settings)
        engines.append(app.state.counts_engine)
        store = PostgresStore(
            create_sessionmaker(app.state.counts_engine),
            secret=settings.jwt_secret.get_secret_value().encode(),
        )
    app.state.metrics.watch_pools(*engines)
    app.state.rate_limiter = RateLimiter(
        enabled=settings.environment != "test", store=store, metrics=app.state.metrics
    )
    app.state.storage = create_storage(settings, app.state.metrics)
    app.state.private_storage = create_private_storage(settings, app.state.metrics)
    app.state.notification_wakeup = asyncio.Event()
    install_wakeup(
        app.state.notification_wakeup,
        # Another process handles the events otherwise, and never tells this one.
        app.state.metrics.event_waiting if settings.notifications_worker == "inline" else None,
    )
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
        removed_hooks={
            "tour": drop_removed_photo,
            "payout": drop_removed_proof,
            "provider": drop_removed_logo,
        },
    )
    app.state.audit_actors = UserActorDirectory()
    app.state.google = google_verifier(settings, app.state.metrics)  # None: Google is off
    app.state.analytics = analytics_context(settings, app.state.metrics)
    app.state.search = search_context(
        settings,
        app.state.metrics,
        app.state.sessionmaker,
        wake=app.state.notification_wakeup.set,
    )
    app.state.payments = payments_context(
        settings,
        app.state.metrics,
        lambda *alert: app.state.error_alerts.payments(*alert),
        wake=app.state.notification_wakeup.set,
    )
    _install_notifications(app, settings)
    # After the notifications, though the order doesn't matter: these two never fail an event.
    app.state.outbox_relay.subscribe("TourApproved", TourApprovedIndexer(app.state.search.index))
    count_booking = AnalyticsSubscriber(app.state.analytics, booking_event)
    for event_type in BOOKING_EVENTS:
        app.state.outbox_relay.subscribe(event_type, count_booking)
    register_exception_handlers(app)
    install_gateway(
        app,
        gateway_config(settings),
        GatewayPorts(
            authenticator=authenticator(settings, app.state.sessionmaker),
            block_source=SqlBlockListSource(app.state.sessionmaker),
            idempotency=idempotency_store(app.state.sessionmaker),
            human=human_check_service(settings, app.state.metrics),
            counts=app.state.rate_limiter,
        ),
        metrics=app.state.metrics,
        on_error=app.state.error_alerts.unexpected_error,
        # Paymob doesn't document its content type. The signature decides, not the header.
        raw_paths=[MEDIA_CONTENT_PATH, rf"^{PAYMENT_CALLBACK_PATH}$"],
        after_client=[AuditContextMiddleware],  # needs the visitor's address
    )
    app.include_router(health_router)
    # Every API route also has the gateway's default rate limits.
    api = APIRouter(prefix=API_PREFIX, dependencies=[Depends(default_limits)])
    api.include_router(auth_router)
    api.include_router(users_router)
    api.include_router(catalog_public_router)
    api.include_router(catalog_admin_router)
    api.include_router(cancellation_router)
    api.include_router(cancellation_admin_router)
    api.include_router(provider_router)
    api.include_router(providers_admin_router)
    api.include_router(tours_public_router)
    api.include_router(tour_features_router)
    api.include_router(tour_search_router)
    api.include_router(tour_search_admin_router)
    api.include_router(provider_tours_router)
    api.include_router(provider_pricing_router)
    api.include_router(pricing_admin_router)
    api.include_router(tours_admin_router)
    api.include_router(bookings_router)
    api.include_router(provider_bookings_router)
    api.include_router(bookings_admin_router)
    api.include_router(booking_payments_router)
    api.include_router(booking_payments_admin_router)
    api.include_router(earnings_router)
    api.include_router(earnings_admin_router)
    api.include_router(payouts_router)
    api.include_router(payouts_admin_router)
    api.include_router(payments_admin_router)
    api.include_router(refunds_router)
    api.include_router(reviews_router)
    api.include_router(reviews_public_router)
    api.include_router(reviews_admin_router)
    api.include_router(users_admin_router)
    api.include_router(settings_admin_router)
    api.include_router(audit_admin_router)
    api.include_router(events_admin_router)
    api.include_router(announcements_admin_router)
    api.include_router(gateway_admin_router)
    api.include_router(api_keys_router)
    api.include_router(notifications_router)
    api.include_router(preferences_router)
    api.include_router(notifications_admin_router)
    api.include_router(media_router)
    api.include_router(media_admin_router)
    api.include_router(analytics_router)
    api.include_router(analytics_admin_router)
    api.include_router(website_errors_router)
    for prefix, tag, scope, everything in (
        ("/provider/analytics", "provider: analytics", own_business, False),
        ("/admin/analytics", "admin: analytics", whole_site, True),
    ):
        api.include_router(
            report_router(prefix, tag, scope, subjects="tours", everything=everything)
        )
    app.include_router(api)
    # Outside the limits above, which would stop the payment company on a busy day.
    app.include_router(payment_callback_router, prefix=API_PREFIX)
    if settings.payments != "off" and settings.payments_gateway == "fake":
        app.include_router(fake_payment_page, prefix=API_PREFIX)
    app.include_router(jobs_router)
    app.include_router(edge_router)
    install_api_docs(app)
    if not settings.s3_bucket:
        files = StaticFiles(directory=settings.media_root, check_dir=False)
        app.mount("/media", files, name="media")
        app.add_route("/media-private/{key:path}", serve_private, include_in_schema=False)
    install_openapi(app)
    return app


def _install_notifications(app: FastAPI, settings: Settings) -> None:
    """The outbox relay hands events to the notification service; the delivery step sends its
    emails. Both run in one worker. A broken template or rule stops the start here."""
    alerts: ErrorAlerts = app.state.error_alerts
    registry, subscriptions = _notification_config()
    directory = UserDirectory()

    def service(session: AsyncSession) -> NotificationService:
        return NotificationService(session, registry, directory, settings)

    app.state.notification_service = service
    app.state.notification_audit = record
    app.state.outbox_relay = OutboxRelay(
        metrics=app.state.metrics, on_dead=lambda types: alerts.background(_dead_events(types))
    )
    consumer = make_consumer(subscriptions, service)
    for event_type in sorted(subscriptions.event_types):
        app.state.outbox_relay.subscribe(event_type, consumer)
    app.state.outbox_relay.subscribe("AnnouncementPublished", AnnouncementFanout(service))
    app.state.outbox_relay.subscribe("BookingProblemReported", AdminProblemFanout(service))
    app.state.outbox_relay.subscribe("PayoutProblemReported", AdminPayoutFanout(service))
    app.state.delivery_step = DeliveryStep(
        app.state.email_sender,
        metrics=app.state.metrics,
        on_dead=alerts.deliveries_failing,
    )

    async def gauges(sessions: Sessions) -> None:
        asked_at = utc_now()
        async with sessions() as session:
            depth = await queue_depth(session)
            app.state.metrics.queues(depth, await oldest_pending(session), asked_at)

    app.state.media_process = MediaProcess(app.state.media, metrics=app.state.metrics)
    app.state.worker = Worker(
        app.state.sessionmaker,
        [
            app.state.outbox_relay,
            app.state.delivery_step,
            app.state.media_process,
            RefundStep(lambda: app.state.payments),
            # Last: it can wait for the AI, and nobody waits for it.
            *([app.state.search.step] if app.state.search.step is not None else []),
        ],
        after_drain=gauges,
        on_failing=lambda: alerts.background([_WORKER_FAILING]),
    )


_WORKER_FAILING = Problem(
    "worker_loop",
    f"The worker that sends emails and refunds failed {MAX_ERRORS_IN_A_ROW} times in a row. It "
    "tries again when something new happens or the jobs run.",
)


def _dead_events(event_types: list[str]) -> list[Problem]:
    return [
        Problem(
            f"event:{event_type}",
            f"An event {event_type} failed {MAX_EVENT_ATTEMPTS} times and was given up. An admin "
            "can see why under Notifications, Dead events, and retry it.",
        )
        for event_type in event_types
    ]


@cache
def _notification_config() -> tuple[TemplateRegistry, Subscriptions]:
    """Loaded once per process: the files do not change while it runs."""
    registry = TemplateRegistry.load(NOTIFICATION_CONFIG / "templates")
    subscriptions = Subscriptions.load(
        NOTIFICATION_CONFIG / "subscriptions.toml", registry, EVENT_TYPES
    )
    return registry, subscriptions
