"""What the website reports (N§6.2), and the reports for owners and admins (N§9)."""

from datetime import UTC, date, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.deps import AdminUser, SessionDep
from app.core.error_catalog import documents
from app.core.errors import UnprocessableError
from app.gateway import Key, RatePolicy, rate_limit
from app.modules.analytics.context import AnalyticsDep
from app.modules.analytics.health import health
from app.modules.analytics.ingest import Ingest
from app.modules.analytics.ports import ReportScope
from app.modules.analytics.reports import By, Period, Reports
from app.modules.analytics.schemas import (
    DemandOut,
    EventBatch,
    FunnelOut,
    HealthOut,
    OverviewOut,
    SubjectsOut,
    TrafficOut,
)

router = APIRouter(prefix="/analytics", tags=["analytics"])
admin_router = APIRouter(prefix="/admin/analytics", tags=["admin: analytics"])

ANALYTICS = RatePolicy("analytics", "60/minute")  # per address
# Everyone together, on all copies: it keeps the free database from filling up.
ANALYTICS_ALL = RatePolicy("analytics-all", "6000/day", key=Key.global_, shared=True)
REPORTS = RatePolicy("analytics-reports", "60/minute", key=Key.principal)
MAX_DAYS = 366
DEFAULT_DAYS = 30


@router.post(
    "/events",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    responses=documents("RATE_LIMITED"),
    dependencies=[rate_limit(ANALYTICS, ANALYTICS_ALL)],
)
async def collect_events(
    body: EventBatch,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    analytics: AnalyticsDep,
) -> None:
    """Report what happened on the website, up to 20 events a call. Anonymous: an access token
    is not needed and changes nothing.

    Always `204` for a well-formed call, also when events are dropped: unknown names, wrong
    properties, tours that are not public, events older than an hour, robots."""
    await Ingest(session, analytics).web(
        body.events, analytics.request_context(request), body.referrer
    )


@admin_router.get("/health", response_model=HealthOut)
async def analytics_health(
    _: AdminUser,
    session: SessionDep,
    analytics: AnalyticsDep,
    days: Annotated[int, Query(ge=1, le=90, description="How many UTC days, today included.")] = 7,
) -> HealthOut:
    """Whether counting works: the events that arrived, what was dropped and why, how much of what
    the server knows the browsers reported too, and the storage used. Counted now, not from the
    daily totals."""
    return await health(session, analytics, days)


def _period(
    analytics: AnalyticsDep,
    first: Annotated[
        date | None,
        Query(alias="from", description="The first UTC day. Default: 30 days with the last one."),
    ] = None,
    last: Annotated[
        date | None, Query(alias="to", description="The last UTC day, included. Default: today.")
    ] = None,
) -> Period:
    """At most 366 days."""
    for name, day in (("from", first), ("to", last)):
        if day is not None and not 2000 <= day.year < 2100:
            raise _wrong(name, "The year must be from 2000 to 2099.")
    last = last or analytics.clock().astimezone(UTC).date()
    period = Period(first or last - timedelta(days=DEFAULT_DAYS - 1), last)
    if period.days < 1:
        raise _wrong("to", "It is before `from`.")
    if period.days > MAX_DAYS:
        raise _wrong("from", f"The period is longer than {MAX_DAYS} days.")
    return period


def _wrong(field: str, reason: str) -> UnprocessableError:
    details = [{"field": field, "reason": reason}]
    return UnprocessableError("VALIDATION_ERROR", "The request is invalid.", details)


PeriodDep = Annotated[Period, Depends(_period)]


def report_router(
    prefix: str, tag: str, scope: ReportScope, *, subjects: str = "subjects", everything: bool
) -> APIRouter:
    """The reports for those whom `scope` lets in. `subjects` is the host's word for them in the
    address. `everything` adds the reports that are about the whole site."""
    reports_of = APIRouter(
        prefix=prefix,
        tags=[tag],
        dependencies=[rate_limit(REPORTS)],
        responses=documents("RATE_LIMITED"),
    )

    def _reports(
        owner: Annotated[UUID | None, Depends(scope)],
        session: SessionDep,
        analytics: AnalyticsDep,
    ) -> Reports:
        if owner is None and not everything:  # a mistake in the host must not open the rest
            raise RuntimeError("This scope must name an owner.")
        return Reports(session, analytics, owner)

    ReportsDep = Annotated[Reports, Depends(_reports)]

    @reports_of.get("/overview", response_model=OverviewOut)
    async def analytics_overview(
        reports: ReportsDep, period: PeriodDep, by: By = "day"
    ) -> OverviewOut:
        """The main numbers, compared with the days before, and how they went over time."""
        return await reports.overview(period, by)

    @reports_of.get(f"/{subjects}", response_model=SubjectsOut)
    async def analytics_subjects(reports: ReportsDep, period: PeriodDep) -> SubjectsOut:
        """Each one's visits, how far they got, and the requests."""
        return await reports.subjects(period)

    @reports_of.get("/funnel", response_model=FunnelOut, responses=documents("NOT_FOUND"))
    async def analytics_funnel(
        reports: ReportsDep,
        period: PeriodDep,
        subject_id: Annotated[
            UUID | None, Query(description="Only this one. Default: all together.")
        ] = None,
    ) -> FunnelOut:
        """How many visits reached each step on the way to a request."""
        return await reports.funnel(period, subject_id)

    if everything:

        @reports_of.get("/traffic", response_model=TrafficOut)
        async def analytics_traffic(reports: ReportsDep, period: PeriodDep) -> TrafficOut:
            """Where visits come from. Groups with fewer than 5 visits are not named."""
            return await reports.traffic(period)

        @reports_of.get("/demand", response_model=DemandOut)
        async def analytics_demand(reports: ReportsDep, period: PeriodDep) -> DemandOut:
            """What people look for, what they don't find, and why requests were refused."""
            return await reports.demand(period)

    return reports_of
