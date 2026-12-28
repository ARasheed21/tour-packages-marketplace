from typing import Annotated

from fastapi import APIRouter, Query, Request

from app import rate_policies
from app.core.clock import utc_now
from app.core.deps import AdminUser, SessionDep
from app.core.error_catalog import documents
from app.gateway import RateLimiterDep, cache_public, client_ip, no_store, rate_limit
from app.modules.media.api import MediaDep
from app.modules.tour_search.report import report
from app.modules.tour_search.schemas import SearchReportOut, TourQuestion, TourSearchAnswer
from app.modules.tour_search.service import find_tours
from app.search.answers import may_be_kept

router = APIRouter(prefix="/search", tags=["tours"])
admin_router = APIRouter(prefix="/admin/search", tags=["admin: search"])


@router.get(
    "/tours",
    responses=documents("RATE_LIMITED"),
    response_model=TourSearchAnswer,
    dependencies=[rate_limit(rate_policies.SEARCH), cache_public()],
)
async def search_tours(
    request: Request,
    question: Annotated[TourQuestion, Query()],
    session: SessionDep,
    media: MediaDep,
    limiter: RateLimiterDep,
) -> TourSearchAnswer:
    """Search with a sentence, in any language. An AI helps to understand it, and the search goes
    on without it when it doesn't answer. Prices, places and visibility are always checked in the
    live data."""

    async def may_use_ai() -> bool:
        return await limiter.allows(rate_policies.SMART_SEARCH, client_ip(request))

    answer = await find_tours(request.app.state.search.search, question, session, media, may_use_ai)
    if answer.mode != "full" or not may_be_kept(question.q or question.words or ""):
        # Shared caches would show the weaker answer for up to a day after a bad minute. And what
        # we don't save, because it holds an email address or a phone number, they shouldn't.
        no_store(request)
    return answer


@admin_router.get("/report", response_model=SearchReportOut)
async def search_report(
    _: AdminUser,
    session: SessionDep,
    days: Annotated[
        int, Query(ge=1, le=90, description="Today and the days before it, in UTC.")
    ] = 30,
) -> SearchReportOut:
    """How often visitors searched with a sentence, what they typed that found nothing, and how
    much of today's free AI allowance is used."""
    return await report(session, utc_now(), days)
