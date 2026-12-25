import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app import rate_policies
from app.core.clock import utc_now
from app.core.deps import AdminUser, ApprovedProvider, SessionDep
from app.core.error_catalog import UNAPPROVED, documents
from app.gateway import RateLimiterDep
from app.modules.pricing.report import report
from app.modules.pricing.schemas import (
    LowestPriceChoice,
    PriceSuggestionDismiss,
    PricingReportOut,
    TourPriceSuggestionsOut,
)
from app.modules.pricing.service import PricingService
from app.modules.tours.schemas import TourDateOut

provider_router = APIRouter(prefix="/provider", tags=["provider: price suggestions"])
admin_router = APIRouter(prefix="/admin/pricing", tags=["admin: price suggestions"])


async def _limit_suggestions(
    user: ApprovedProvider, limiter: RateLimiterDep, request: Request
) -> None:
    await limiter.hit(rate_policies.PRICE_SUGGESTIONS, str(user.id), request=request)


@provider_router.post(
    "/tours/{tour_id}/price-suggestions",
    responses=documents(*UNAPPROVED, "RATE_LIMITED"),
    response_model=TourPriceSuggestionsOut,
    dependencies=[Depends(_limit_suggestions)],
)
async def suggest_prices(
    tour_id: uuid.UUID, user: ApprovedProvider, session: SessionDep
) -> TourPriceSuggestionsOut:
    """A suggested price for each coming date, or the reason why there is none. It changes no
    price. Asking again returns the same suggestions while they still hold."""
    return await PricingService(session).suggest(user, tour_id)


@provider_router.post(
    "/price-suggestions/{suggestion_id}/dismiss",
    responses=documents(*UNAPPROVED, "SUGGESTION_OUTDATED"),
    status_code=status.HTTP_204_NO_CONTENT,
)
async def dismiss_price_suggestion(
    suggestion_id: uuid.UUID,
    body: PriceSuggestionDismiss,
    user: ApprovedProvider,
    session: SessionDep,
) -> None:
    """Say no. A change in the same direction isn't suggested again for this date for 14 days."""
    await PricingService(session).dismiss(user, suggestion_id, body.reason)


@provider_router.post(
    "/price-suggestions/{suggestion_id}/use",
    responses=documents(*UNAPPROVED, "SUGGESTION_OUTDATED"),
    response_model=TourDateOut,
)
async def use_price_suggestion(
    suggestion_id: uuid.UUID, user: ApprovedProvider, session: SessionDep
) -> TourDateOut:
    """Give the date the suggested price. It is worked out again first: when it would be another
    one by now, nothing changes and you get 409 SUGGESTION_OUTDATED."""
    date, tour = await PricingService(session).use(user, suggestion_id)
    return TourDateOut.build(date, tour)


@provider_router.put(
    "/tours/{tour_id}/lowest-price",
    responses=documents(*UNAPPROVED),
    status_code=status.HTTP_204_NO_CONTENT,
)
async def set_lowest_price(
    tour_id: uuid.UUID, body: LowestPriceChoice, user: ApprovedProvider, session: SessionDep
) -> None:
    """Suggestions for this tour never go below this price. You can still set a lower one."""
    await PricingService(session).set_lowest_price(user, tour_id, body.lowest_price)


@admin_router.get("/report", response_model=PricingReportOut)
async def pricing_report(
    _: AdminUser,
    session: SessionDep,
    days: Annotated[
        int, Query(ge=1, le=366, description="Suggestions made in the last so many days.")
    ] = 90,
) -> PricingReportOut:
    """How many price suggestions were used and dismissed, and the bookings before and after. It
    shows what happened next, not what a suggestion caused."""
    return await report(session, utc_now(), days)
