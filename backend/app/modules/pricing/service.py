"""Price suggestions for a provider's own dates. Nothing here changes a price by itself: `use`
does, when the provider presses the button, through the same function as a normal price edit.

Everything that reads or writes suggestions of a tour takes the tour's full lock before them, so
two tabs can't save two of them, and `use` can't meet `suggest` in the opposite order. `suggest`
holds the provider before the tour, as the platform's lock order asks: saving a suggestion refers
to the provider, and a suspension takes the two in that order."""

import uuid
from collections.abc import Mapping
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from typing import Any

from pricing_engine import NoSuggestion, Suggestion, recommend
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.core.errors import ConflictError, NotFoundError
from app.integrations.pricing import tour_facts
from app.modules.pricing.models import (
    DismissReason,
    PriceLowest,
    PriceSuggestion,
    SuggestionStatus,
)
from app.modules.pricing.schemas import (
    DatePriceOut,
    NoPriceSuggestionOut,
    PriceSuggestionOut,
    TourPriceSuggestionsOut,
)
from app.modules.settings.service import load_settings
from app.modules.tours.models import Tour, TourDate, TourDateStatus, TourStatus
from app.modules.tours.pricing import refresh_from_price, set_date_price
from app.modules.tours.repository import TourRepository
from app.modules.tours.schemas import CENTS
from app.modules.tours.service import TourService, provider_id_of
from app.modules.users.models import ProviderProfile, User
from app.pricing_config import DISMISSED, TOUR_PRICING, TourFacts

MAX_DATES = 100


def _outdated() -> ConflictError:
    return ConflictError("SUGGESTION_OUTDATED", "This suggestion is out of date. Ask for new ones.")


def _not_found() -> NotFoundError:
    return NotFoundError("Price suggestion not found.")


def _plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    return value.isoformat() if isinstance(value, datetime) else value


def _reasons(found: Suggestion) -> list[dict[str, str]]:
    return [
        {"code": r.code, "percent": str(r.percent), "message": r.message} for r in found.reasons
    ]


def _facts(facts: TourFacts) -> dict[str, Any]:
    return {name: _plain(value) for name, value in asdict(facts).items()}


def _same(saved: PriceSuggestion, found: Suggestion) -> bool:
    """Whether the saved one still says what a new one would."""
    return (
        saved.current_price == found.current
        and saved.suggested_price == found.price
        and [reason["code"] for reason in saved.reasons] == [r.code for r in found.reasons]
        and saved.engine_version == found.engine_version
        and saved.policy_version == found.policy_version
    )


def _bring_up_to_date(saved: PriceSuggestion, found: Suggestion, facts: TourFacts) -> None:
    reasons, latest = _reasons(found), _facts(facts)
    if saved.reasons != reasons or saved.facts != latest:
        saved.reasons, saved.facts = reasons, latest


class PricingService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def suggest(self, user: User, tour_id: uuid.UUID) -> TourPriceSuggestionsOut:
        # The lock that saving a suggestion would take on the provider later, after the tour's.
        provider = select(ProviderProfile.id).where(ProviderProfile.id == provider_id_of(user))
        await self.session.execute(provider.with_for_update(read=True, key_share=True))
        tour = await TourService(self.session).get_own(user, tour_id, for_update=True)
        enabled = (await load_settings(self.session)).price_suggestions
        lowest = select(PriceLowest.lowest_price).where(PriceLowest.tour_id == tour.id)
        answer = TourPriceSuggestionsOut(
            enabled=enabled, lowest_price=await self.session.scalar(lowest), items=[]
        )
        if enabled and tour.status is TourStatus.published:
            answer.items = await self._for_dates(tour, utc_now())
        await self.session.commit()
        return answer

    async def _for_dates(self, tour: Tour, now: datetime) -> list[DatePriceOut]:
        stmt = (
            select(TourDate)
            .where(
                TourDate.tour_id == tour.id,
                TourDate.status == TourDateStatus.open,
                TourDate.starts_at > now,
            )
            .order_by(TourDate.starts_at)
            .limit(MAX_DATES)
            # As they are now, under the tour's lock.
            .execution_options(populate_existing=True)
        )
        dates = (await self.session.scalars(stmt)).all()
        facts = await tour_facts(self.session, tour, dates, now)
        found = await self._decide(facts, now)
        saved = await self._keep_open(tour, facts, found, now)
        for date_id, answer in found.items():
            if isinstance(answer, Suggestion) and date_id not in saved:
                saved[date_id] = PriceSuggestion(
                    tour_id=tour.id,
                    tour_date_id=date_id,
                    provider_id=tour.provider_id,
                    current_price=answer.current.quantize(CENTS),
                    suggested_price=answer.price.quantize(CENTS),
                    currency=answer.currency,
                    reasons=_reasons(answer),
                    evidence=answer.evidence,
                    facts=_facts(facts[date_id]),
                    engine_version=answer.engine_version,
                    policy_version=answer.policy_version,
                    created_at=now,
                    expires_at=answer.expires_at,
                )
                self.session.add(saved[date_id])
        await self.session.flush()
        return [_out(date_id, answer, saved.get(date_id)) for date_id, answer in found.items()]

    async def _decide(
        self, facts: Mapping[uuid.UUID, TourFacts], now: datetime
    ) -> dict[uuid.UUID, Suggestion | NoSuggestion]:
        """The engine's answer for each date, or that the provider said no to it lately."""
        P = PriceSuggestion
        stmt = select(P.tour_date_id, P.suggested_price > P.current_price).where(
            P.tour_date_id.in_(facts),
            P.status == SuggestionStatus.dismissed,
            P.answered_at > now - DISMISSED,
        )
        refused = {(date_id, raised) for date_id, raised in await self.session.execute(stmt)}
        found: dict[uuid.UUID, Suggestion | NoSuggestion] = {}
        for date_id, known in facts.items():
            answer = recommend(known, TOUR_PRICING, now)
            if isinstance(answer, Suggestion) and (
                (date_id, answer.price > answer.current) in refused
            ):
                code = "dismissed_recently"
                answer = NoSuggestion(code, TOUR_PRICING.messages[code])
            found[date_id] = answer
        return found

    async def _keep_open(
        self,
        tour: Tour,
        facts: Mapping[uuid.UUID, TourFacts],
        found: Mapping[uuid.UUID, Suggestion | NoSuggestion],
        now: datetime,
    ) -> dict[uuid.UUID, PriceSuggestion]:
        """The open suggestions that still hold. The others end here."""
        stmt = (
            select(PriceSuggestion)
            .where(
                PriceSuggestion.tour_id == tour.id, PriceSuggestion.status == SuggestionStatus.open
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        kept: dict[uuid.UUID, PriceSuggestion] = {}
        for saved in (await self.session.scalars(stmt)).all():
            date_id = saved.tour_date_id
            answer = found.get(date_id)
            if isinstance(answer, Suggestion) and saved.expires_at > now and _same(saved, answer):
                # The same price for the same reasons, but maybe a day or a booking later.
                _bring_up_to_date(saved, answer, facts[date_id])
                kept[date_id] = saved
            else:
                saved.status = SuggestionStatus.expired
        await self.session.flush()  # before new ones: a date has at most one that is open
        return kept

    async def dismiss(
        self, user: User, suggestion_id: uuid.UUID, reason: DismissReason | None
    ) -> None:
        tour_id, _ = await self._where(user, suggestion_id)
        await TourService(self.session).get_own(user, tour_id, for_update=True)
        saved = await self._lock(suggestion_id)
        if saved.status != SuggestionStatus.dismissed:  # twice is fine, and changes nothing
            now = utc_now()
            if saved.status != SuggestionStatus.open or saved.expires_at <= now:
                raise _outdated()
            saved.status = SuggestionStatus.dismissed
            saved.dismiss_reason, saved.answered_at = reason, now
        await self.session.commit()

    async def use(self, user: User, suggestion_id: uuid.UUID) -> tuple[TourDate, Tour]:
        _, date_id = await self._where(user, suggestion_id)
        locked = await TourRepository(self.session).lock_own_date(date_id, provider_id_of(user))
        if locked is None:
            raise _not_found()
        date, tour = locked
        saved = await self._lock(suggestion_id)
        now = utc_now()
        if (
            saved.status != SuggestionStatus.open
            or saved.expires_at <= now
            or tour.status is not TourStatus.published
            or date.status is not TourDateStatus.open
            or not (await load_settings(self.session)).price_suggestions
        ):
            raise _outdated()
        facts = await tour_facts(self.session, tour, [date], now)
        answer = (await self._decide(facts, now))[date.id]
        if (
            not isinstance(answer, Suggestion)
            or answer.current != saved.current_price
            or answer.price != saved.suggested_price
        ):
            raise _outdated()
        await set_date_price(self.session, tour, date, saved.suggested_price, user.id, saved.id)
        _bring_up_to_date(saved, answer, facts[date.id])
        saved.status, saved.answered_at = SuggestionStatus.used, now
        await refresh_from_price(self.session, tour, now)
        await self.session.commit()
        await self.session.refresh(date)
        return date, tour

    async def set_lowest_price(self, user: User, tour_id: uuid.UUID, price: Decimal | None) -> None:
        tour = await TourService(self.session).get_own(user, tour_id, for_update=True)
        if price is None:
            await self.session.execute(delete(PriceLowest).where(PriceLowest.tour_id == tour.id))
        else:
            await self.session.merge(PriceLowest(tour_id=tour.id, lowest_price=price))
        await self.session.commit()

    async def _where(self, user: User, suggestion_id: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID]:
        """The tour and date of the provider's own suggestion. They never change, so they can be
        read before the locks."""
        stmt = select(PriceSuggestion.tour_id, PriceSuggestion.tour_date_id).where(
            PriceSuggestion.id == suggestion_id,
            PriceSuggestion.provider_id == provider_id_of(user),
        )
        row = (await self.session.execute(stmt)).one_or_none()
        if row is None:
            raise _not_found()
        return row.tour_id, row.tour_date_id

    async def _lock(self, suggestion_id: uuid.UUID) -> PriceSuggestion:
        saved = await self.session.get(
            PriceSuggestion, suggestion_id, with_for_update=True, populate_existing=True
        )
        if saved is None:  # the scheduled run deleted it just now
            raise _not_found()
        return saved


def _out(
    date_id: uuid.UUID, answer: Suggestion | NoSuggestion, saved: PriceSuggestion | None
) -> DatePriceOut:
    if isinstance(answer, NoSuggestion):
        none = NoPriceSuggestionOut(reason=answer.reason, message=answer.message)
        return DatePriceOut(tour_date_id=date_id, suggestion=None, none=none)
    suggestion = PriceSuggestionOut.model_validate(saved)
    return DatePriceOut(tour_date_id=date_id, suggestion=suggestion, none=None)
