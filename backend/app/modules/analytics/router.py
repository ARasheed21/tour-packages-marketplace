"""What the website reports (N§6.2), and the health report for admins (N§9)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.deps import AdminUser, SessionDep
from app.core.error_catalog import documents
from app.gateway import Key, RatePolicy, rate_limit
from app.modules.analytics.context import AnalyticsDep
from app.modules.analytics.ingest import Ingest
from app.modules.analytics.reports import health
from app.modules.analytics.schemas import EventBatch, HealthOut

router = APIRouter(prefix="/analytics", tags=["analytics"])
admin_router = APIRouter(prefix="/admin/analytics", tags=["admin: analytics"])

ANALYTICS = RatePolicy("analytics", "60/minute")  # per address
ANALYTICS_ALL = RatePolicy("analytics-all", "6000/day", key=Key.global_)  # everyone together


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
