"""POST /internal/tick: the scheduled work, called every 30 minutes by the website's Worker
(frontend/worker/jobs.ts) and, as a backup, by .github/workflows/jobs.yml.

Not in the API documentation. Without the right JOBS_TOKEN it answers 404, like a route that
does not exist. Safe to call twice at once: every job skips rows another one holds.
"""

import secrets
from typing import Any

import structlog
from fastapi import APIRouter, Request

from app import rate_policies
from app.core.alerts import ErrorAlerts, Problem
from app.core.clock import utc_now
from app.core.config import Settings, get_settings
from app.core.daily import count_today, forget_today
from app.core.database_size import report_database_size
from app.core.errors import NotFoundError
from app.core.jobs import Job, JobsRun, run_jobs
from app.core.metrics import Metrics
from app.core.worker import Sessions, Worker
from app.gateway import GatewayError, RateLimitedError, RateLimiter, budget
from app.gateway.identity import authenticator_of, credentials_of
from app.integrations.gateway import cleanup_gateway_tables
from app.integrations.notifications import purge, scan_reminders
from app.integrations.payments import expire_unpaid
from app.integrations.search import SearchContext
from app.modules.analytics.api import (
    AnalyticsContext,
    clean_up_analytics,
    compare_offers,
    roll_up_days,
)
from app.modules.audit.retention import purge as purge_audit
from app.modules.audit.seal import head as audit_head
from app.modules.audit.seal import seal as seal_audit
from app.modules.auth.cleanup import delete_old_sign_ins
from app.modules.auth.sessions import forget_session_details
from app.modules.bookings.closing import close_unanswered, complete_due, finish_suspensions
from app.modules.bookings.counts import report_wrong_counts
from app.modules.media.api import (
    MediaContext,
    backfill_media,
    cleanup_media,
    reconcile_due,
    reconcile_media,
)
from app.modules.payments.api import (
    PaymentsContext,
    ask_about_ended,
    catch_up,
    check_ledger,
    refresh_rate,
    remind,
)
from app.modules.pricing.retention import clean_up_suggestions
from app.modules.tours.pricing import refresh_from_prices
from app.modules.tours.refresh import refresh_tour_times
from app.search.retention import clean_up as clean_up_search

log = structlog.get_logger()

router = APIRouter(include_in_schema=False)

TICK_BUDGET = 25.0  # seconds; GitHub's curl waits 60
REQUEST_BUDGET = 55.0  # the gateway stops the request after this
# Kept free by the two jobs that use whatever time there is, for the short ones after them.
AFTER_DRAIN = 6.0
AFTER_BACKFILL = 3.0

JOBS_SCOPE = "jobs:run"


async def _authorised(request: Request, settings: Settings) -> bool:
    """JOBS_TOKEN as a bearer token, or an API key with the jobs:run scope."""
    found = credentials_of(request)
    if found is not None and found.scheme == "api_key":
        try:
            facts = await authenticator_of(request).check_api_key(request, found.value)
        except RateLimitedError:
            raise
        except GatewayError:
            return False
        return JOBS_SCOPE in facts.scopes
    if settings.jobs_token is None:
        return False
    expected = f"Bearer {settings.jobs_token.get_secret_value()}"
    given = request.headers.get("Authorization", "")
    return secrets.compare_digest(given.encode(), expected.encode())


def tick_jobs(
    sessions: Sessions,
    worker: Worker,
    media: MediaContext,
    analytics: AnalyticsContext,
    payments: PaymentsContext,
    search: SearchContext,
    alerts: ErrorAlerts,
    database_limit_mb: int,
) -> list[Job]:
    async def expire_bookings(_: float) -> int:
        return len(await close_unanswered(sessions))

    async def suspended_requests(left: float) -> dict[str, int]:
        closed = await finish_suspensions(sessions, seconds=min(left, 10.0))
        return {"suspended_requests": len(closed)} if closed else {}

    async def exchange_rate(_: float) -> dict[str, int]:
        return {"exchange_rate": await refresh_rate(sessions, payments)} if payments.on else {}

    async def payment_timeouts(left: float) -> dict[str, int]:
        closed = await expire_unpaid(sessions, payments, seconds=min(left, 12.0))
        return {"payment_timeouts": len(closed)} if payments.on or closed else {}

    async def late_payments(left: float) -> dict[str, int]:
        found = await ask_about_ended(sessions, payments, seconds=min(left, 6.0))
        return {"late_payments": found} if found else {}

    async def complete_bookings(_: float) -> int:
        return len(await complete_due(sessions))

    async def ledger(_: float) -> dict[str, int]:
        added = await catch_up(sessions, payments)
        wrong = 0
        if await count_today(sessions, "ledger_check") == 1:  # it reads every payment
            try:
                wrong = await check_ledger(sessions, payments)
            except Exception:
                await forget_today(sessions, "ledger_check")  # the next run checks
                raise
        counts = {"ledger_added": added, "ledger_wrong": wrong}
        return {name: count for name, count in counts.items() if count}

    async def counts(_: float) -> dict[str, int]:
        wrong = 0
        if await count_today(sessions, "count_check") == 1:  # it reads every booking
            told = False
            try:
                wrong, told = await report_wrong_counts(sessions, alerts)
            finally:
                if not told:  # the next run checks again
                    await forget_today(sessions, "count_check")
        return {"counts_wrong": wrong} if wrong else {}

    async def reminders(_: float) -> int:
        return await scan_reminders(sessions, utc_now())

    async def payout_reminders(_: float) -> dict[str, int]:
        asked = await remind(sessions, payments)
        return {"payout_reminders": asked} if asked else {}

    async def drain(left: float) -> dict[str, int]:
        # Also sends what the jobs above just queued.
        # The background worker does the search step: it waits for the AI, and jobs come after this.
        done = await worker.drain(max(left - AFTER_DRAIN, 1.0), without=("search",))
        return {
            "events": done.get("outbox", 0),
            "deliveries": done.get("deliveries", 0),
            "media_processed": done.get("media", 0),
        } | ({"refunds_handled": done.get("refunds", 0)} if payments.on else {})

    async def retention(_: float) -> int:
        return await purge(sessions, utc_now())

    async def audit_retention(_: float) -> dict[str, int]:
        return await purge_audit(sessions, utc_now())

    async def audit_seal(_: float) -> dict[str, int]:
        return {"audit_sealed": (await seal_audit(sessions, utc_now()))["audit_sealed"]}

    async def media_cleanup(left: float) -> dict[str, int]:
        return await cleanup_media(sessions, media, utc_now(), seconds=min(left / 2, 15.0))

    async def media_backfill(left: float) -> dict[str, int]:
        return await backfill_media(sessions, media, seconds=left - AFTER_BACKFILL)

    async def media_reconcile(_: float) -> dict[str, int]:
        now = utc_now()
        return await reconcile_media(sessions, media, now) if reconcile_due(now) else {}

    async def tour_times_refresh(_: float) -> dict[str, int]:
        moved = await refresh_tour_times(sessions, utc_now())
        return {"tour_times_refreshed": moved} if moved else {}

    async def gateway_cleanup(_: float) -> dict[str, int]:
        return await cleanup_gateway_tables(sessions)

    async def session_details(_: float) -> dict[str, int]:
        days = get_settings().audit_ip_retention_days
        wiped = await forget_session_details(sessions, utc_now(), days)
        return {"session_details_wiped": wiped} if wiped else {}

    async def old_sign_ins(_: float) -> dict[str, int]:
        deleted = await delete_old_sign_ins(sessions, utc_now())
        return {"old_sign_ins_deleted": deleted} if deleted else {}

    async def database_size(_: float) -> dict[str, int]:
        if await count_today(sessions, "database_size") == 1:
            told = False
            try:
                told = await report_database_size(sessions, alerts, database_limit_mb, utc_now())
            finally:
                if not told:
                    await forget_today(sessions, "database_size")
        return {}

    async def from_prices(_: float) -> dict[str, int]:
        corrected = await refresh_from_prices(sessions, utc_now())
        return {"from_prices": corrected} if corrected else {}

    async def price_suggestions(_: float) -> dict[str, int]:
        done = await clean_up_suggestions(sessions, utc_now())
        return {"price_suggestions": done} if done else {}

    async def search_compare(left: float) -> dict[str, int]:
        changed = await search.index.compare(sessions, seconds=min(left / 2, 5.0))
        search.wake()  # for these, and for those that waited for the AI
        return {"search_changed": changed} if changed else {}

    async def search_cleanup(_: float) -> dict[str, int]:
        deleted = await clean_up_search(sessions, search.tables, utc_now())
        return {"search_deleted": deleted} if deleted else {}

    async def analytics_rollup(_: float) -> int:
        return await roll_up_days(sessions, analytics, utc_now())

    async def analytics_history(_: float) -> int:
        return await compare_offers(sessions, analytics, utc_now())

    async def analytics_cleanup(_: float) -> int:
        return await clean_up_analytics(sessions, analytics, utc_now())

    return [
        Job("expire_bookings", expire_bookings),
        Job("complete_bookings", complete_bookings),
        Job("suspended_requests", suspended_requests),
        Job("exchange_rate", exchange_rate),
        Job("payment_timeouts", payment_timeouts),
        Job("late_payments", late_payments),
        Job("ledger", ledger),
        Job("counts", counts),
        Job("reminders", reminders),
        Job("payout_reminders", payout_reminders),
        Job("worker", drain),
        Job("retention", retention),
        Job("audit_retention", audit_retention),
        Job("audit_seal", audit_seal),
        Job("media_cleanup", media_cleanup),
        Job("media_backfill", media_backfill),
        Job("media_reconcile", media_reconcile),
        Job("tour_times_refresh", tour_times_refresh),  # rare, and cheap when nothing changed
        Job("idempotency_cleanup", gateway_cleanup),
        Job("session_details", session_details),
        Job("old_sign_ins", old_sign_ins),
        Job("database_size", database_size),
        Job("from_prices", from_prices),
        Job("price_suggestions", price_suggestions),
        Job("search_compare", search_compare),
        Job("search_cleanup", search_cleanup),
        # Last, so they never take the time of the bookings and emails above.
        Job("analytics_rollup", analytics_rollup),
        Job("analytics_history", analytics_history),
        Job("analytics_cleanup", analytics_cleanup),
    ]


@router.post("/internal/tick", dependencies=[budget(REQUEST_BUDGET)])
async def tick(request: Request) -> dict[str, Any]:
    metrics: Metrics = request.app.state.metrics
    try:
        run = await _run(request)
    except GatewayError as exc:
        if exc.status_code >= 500:  # otherwise it was refused, and no run
            metrics.jobs_not_started()
        raise
    except BaseException:  # also when the time ran out; such as a database that is down
        metrics.jobs_not_started()
        raise
    metrics.jobs(run, utc_now())
    return await _report(request, run)


async def _run(request: Request) -> JobsRun:
    settings: Settings = request.app.state.settings
    if not await _authorised(request, settings):
        raise NotFoundError()
    limiter: RateLimiter = request.app.state.rate_limiter
    await limiter.hit(rate_policies.TICK, request=request)
    worker: Worker = request.app.state.worker
    # The worker's sessions: the background work's own connections, never a request's.
    state = request.app.state
    alerts: ErrorAlerts = state.error_alerts
    jobs = tick_jobs(
        worker.sessions,
        worker,
        state.media,
        state.analytics,
        state.payments,
        state.search,
        alerts,
        settings.database_limit_mb,
    )
    return await run_jobs(jobs, TICK_BUDGET)


async def _report(request: Request, run: JobsRun) -> dict[str, Any]:
    worker: Worker = request.app.state.worker
    alerts: ErrorAlerts = request.app.state.error_alerts
    problems = run.problems()
    # Published in the GitHub Actions log: if the database's history is rewritten later, it no
    # longer leads to the heads printed there (A§10).
    head: dict[str, Any] | None = None
    try:
        async with worker.sessions() as session:
            head = await audit_head(session)
    except Exception as exc:  # the jobs' counts still matter more
        log.error("audit_head_failed", exc_info=exc)
        problems.append(Problem("audit_head", "The head of the audit log could not be read."))
    await alerts.background(problems)
    return {
        "jobs": run.done,
        "failed_items": run.failed_items,
        "skipped": run.skipped,
        "audit_head": head,
    }
