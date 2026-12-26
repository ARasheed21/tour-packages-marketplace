import secrets
import uuid
from collections.abc import Mapping
from datetime import timedelta
from decimal import Decimal
from typing import Any

from fastapi import Request
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.core.clock import utc_now
from app.core.db import violated_constraint
from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.core.pagination import PageParams, id_from_cursor, split_page
from app.core.slugs import MAX_SLUG_LENGTH, slugify
from app.modules.audit.service import record
from app.modules.cancellation.service import default_policy, get_policy
from app.modules.catalog.service import CatalogService
from app.modules.media import api as media_api
from app.modules.media.api import MediaContext
from app.modules.tours.features import save_answers
from app.modules.tours.models import REQUIRED_FOR_REVIEW, Tour, TourDate, TourStatus
from app.modules.tours.pricing import refresh_from_price, set_date_price, set_tour_price
from app.modules.tours.repository import TourRepository
from app.modules.tours.schemas import TourCreate, TourDateCreate, TourDateUpdate, TourUpdate
from app.modules.tours.states import DATES_LOCKED, EDITABLE, LIVE_CHANGES, TourAction, next_status
from app.modules.tours.times import place, start_of, validate_zone
from app.modules.tours.workflow import apply_action
from app.modules.users.models import User

MAX_TOURS = 200  # of one provider, whatever their status
DATES_AHEAD = timedelta(days=730)  # one date a day at most, so this also limits how many
_SUFFIX_BYTES = 3  # 6 hex characters


def make_slug(title: str) -> str:
    """A readable slug with a random suffix, so equal titles can share the readable part."""
    try:
        base = slugify(title)
    except ValueError:  # no ASCII letters or digits, e.g. an Arabic title
        base = "tour"
    room = MAX_SLUG_LENGTH - _SUFFIX_BYTES * 2 - 1
    return f"{base[:room].rstrip('-')}-{secrets.token_hex(_SUFFIX_BYTES)}"


def _date_exists() -> ConflictError:
    return ConflictError("TOUR_DATE_EXISTS", "This tour already has this date.")


def _has_bookings() -> ConflictError:
    return ConflictError(
        "DATE_HAS_BOOKINGS",
        "Travelers have booked a date that hasn't started, so its time can't change now. "
        "Ask our team if it has to.",
    )


def _not_editable(status: TourStatus) -> ConflictError:
    return ConflictError(
        "TOUR_NOT_EDITABLE",
        f"A tour that is {status.value} cannot be edited.",
        {"status": status.value},
    )


def provider_id_of(user: User) -> uuid.UUID:
    if user.provider_profile is None:  # every provider user is created with a profile
        raise NotFoundError("Provider profile not found.")
    return user.provider_profile.id


class TourService:
    """A provider managing their own tours."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = TourRepository(session)

    async def create(self, user: User, data: TourCreate) -> Tour:
        values = data.model_dump()
        await self._check_catalog(values)
        if values["time_zone"] is not None:
            validate_zone(values["time_zone"])
        provider_id = provider_id_of(user)
        if await self.repo.count_of_provider(provider_id) >= MAX_TOURS:
            raise ConflictError(
                "TOO_MANY_TOURS",
                f"You can have at most {MAX_TOURS} tours. Delete a draft you don't need first.",
                {"limit": MAX_TOURS},
            )
        slug = await self._free_slug(data.title)
        tour = Tour(
            provider_id=provider_id,
            slug=slug,
            cancellation_policy_id=(await default_policy(self.session)).id,
            **values,
        )
        self.session.add(tour)
        await self.session.commit()
        return await self._reload(tour)

    async def list_own(
        self, user: User, status: TourStatus | None, params: PageParams
    ) -> tuple[list[Tour], str | None]:
        rows = await self.repo.list_page(
            provider_id=provider_id_of(user),
            status=status,
            limit=params.limit,
            before_id=id_from_cursor(params.cursor),
        )
        return split_page(rows, params.limit)

    async def get_own(self, user: User, tour_id: uuid.UUID, *, for_update: bool = False) -> Tour:
        tour = await self.repo.get(tour_id, provider_id=provider_id_of(user), for_update=for_update)
        if tour is None:
            raise NotFoundError("Tour not found.")
        return tour

    async def update(self, user: User, tour_id: uuid.UUID, data: TourUpdate) -> Tour:
        tour = await self.get_editable(user, tour_id)
        values = data.model_dump(exclude_unset=True)
        await self._check_catalog(values)
        if values.get("time_zone") is not None:
            validate_zone(values["time_zone"])
        moves_dates = any(
            field in values and values[field] != getattr(tour, field)
            for field in ("time_zone", "duration_days")
        )
        if "title" in values and values["title"] != tour.title and tour.published_at is None:
            tour.slug = await self._free_slug(values["title"])
        # Checked before anything changes: dates that haven't started move with the zone or
        # the duration, and travelers who booked one must not find it moved.
        dates = await self._dates_to_move(tour) if moves_dates else []
        if tour.published_at is not None and "price_per_person" in values:
            # Travelers have seen its price, so the change is logged. A draft's isn't.
            await set_tour_price(self.session, tour, values.pop("price_per_person"), user.id)
        for field, value in values.items():
            setattr(tour, field, value)
        for item in dates:  # dates that have started keep their instants: they are history
            place(item, tour)
        return await self._save_prices(tour)

    async def _dates_to_move(self, tour: Tour) -> list[TourDate]:
        dates = await self.repo.lock_dates_not_started(tour.id, utc_now())
        if await self.repo.dates_with_open_bookings([d.id for d in dates]):
            raise _has_bookings()
        return dates

    async def delete(self, user: User, tour_id: uuid.UUID, media: MediaContext) -> None:
        tour = await self.get_own(user, tour_id, for_update=True)
        if tour.status is not TourStatus.draft:
            raise ConflictError("TOUR_NOT_DELETABLE", "Only draft tours can be deleted.")
        media_ids = [i.media_id for i in tour.images]
        await self.session.delete(tour)
        await self.session.flush()  # the photos' rows go before their media items are let go
        await media_api.detach(self.session, media, media_ids)
        await self.session.commit()

    async def choose_policy(self, user: User, tour_id: uuid.UUID, policy_id: uuid.UUID) -> Tour:
        """The policy that new bookings get, also while the tour is live. The tour's lock waits
        for bookings being made, so each of them has either the old or the new one."""
        tour = await self.get_own(user, tour_id, for_update=True)
        if tour.status not in LIVE_CHANGES:
            raise _not_editable(tour.status)
        policy = await get_policy(self.session, policy_id)
        if policy.id == tour.cancellation_policy_id:
            await self.session.commit()  # nothing to save, but this releases the lock
            return await self._reload(tour)
        if not policy.is_active:
            raise ConflictError(
                "CANCELLATION_POLICY_INACTIVE", "This cancellation policy can't be chosen any more."
            )
        before = tour.policy.name if tour.policy else None
        tour.cancellation_policy_id = policy.id
        await record(
            self.session,
            AuditEntry(
                actor_id=user.id,
                action="tour.policy_changed",
                entity_type="tour",
                entity_id=tour.id,
                changes={"cancellation_policy": [before, policy.name]},
                metadata={"policy_id": str(policy.id)},
            ),
        )
        await self.session.commit()
        return await self._reload(tour)

    async def set_features(
        self, user: User, tour_id: uuid.UUID, answers: Mapping[str, bool | None]
    ) -> Tour:
        """What the provider says the tour offers, also while it is live. Changes only the
        given answers."""
        tour = await self.get_own(user, tour_id, for_update=True)
        if tour.status not in LIVE_CHANGES:
            raise _not_editable(tour.status)
        changes = await save_answers(self.session, tour, answers)
        if changes:
            await record(
                self.session,
                AuditEntry(
                    actor_id=user.id,
                    action="tour.features_changed",
                    entity_type="tour",
                    entity_id=tour.id,
                    changes=changes,
                ),
            )
        await self.session.commit()
        return await self._reload(tour)

    async def set_price(self, user: User, tour_id: uuid.UUID, price: Decimal) -> Tour:
        """What new bookings cost on dates without a price of their own, also while the tour is
        live. The tour's lock waits for bookings being made, like in choose_policy."""
        tour = await self.get_own(user, tour_id, for_update=True)
        if tour.status not in LIVE_CHANGES:
            raise _not_editable(tour.status)
        await set_tour_price(self.session, tour, price, user.id)
        return await self._save_prices(tour)

    async def _save_prices(self, tour: Tour) -> Tour:
        await refresh_from_price(self.session, tour, utc_now())
        await self.session.commit()
        return await self._reload(tour)

    # --- review workflow ---------------------------------------------------------

    async def submit(self, user: User, tour_id: uuid.UUID, request: Request) -> Tour:
        tour = await self.get_own(user, tour_id, for_update=True)
        next_status(tour.status, TourAction.submit)  # report a wrong state before missing fields
        missing = [f for f in REQUIRED_FOR_REVIEW if getattr(tour, f) is None]
        if not tour.images:
            missing.append("images")
        if missing:
            raise UnprocessableError(
                "TOUR_INCOMPLETE",
                "Complete the tour before submitting it for review.",
                {"missing": missing},
            )
        await self._check_catalog(
            {"category_id": tour.category_id, "destination_id": tour.destination_id}
        )
        return await self._act(tour, TourAction.submit, user, request)

    async def unpublish(self, user: User, tour_id: uuid.UUID, request: Request) -> Tour:
        tour = await self.get_own(user, tour_id, for_update=True)
        return await self._act(tour, TourAction.unpublish, user, request)

    async def _act(self, tour: Tour, action: TourAction, user: User, request: Request) -> Tour:
        await apply_action(self.session, tour, action, actor_id=user.id, request=request)
        await self.session.commit()
        return await self._reload(tour)

    # --- dates -----------------------------------------------------------------

    async def list_dates(self, user: User, tour_id: uuid.UUID) -> tuple[Tour, list[TourDate]]:
        tour = await self.get_own(user, tour_id)
        return tour, await self.repo.list_dates(tour_id)

    async def add_date(
        self, user: User, tour_id: uuid.UUID, data: TourDateCreate
    ) -> tuple[TourDate, Tour]:
        tour = await self.get_own(user, tour_id, for_update=True)
        self._check_dates_unlocked(tour.status)
        latest = (utc_now() + DATES_AHEAD).date()
        if data.date > latest:
            raise UnprocessableError(
                "DATE_TOO_FAR",
                "Dates can be at most two years ahead.",
                {"latest": latest.isoformat()},
            )
        item = TourDate(
            tour_id=tour_id,
            date=data.date,
            start_time=start_of(tour, data.start_time),
            capacity=data.capacity,
            price_per_person=data.price_per_person,
            # After the tour's lock, like the log of prices: the date starts with the price that
            # the tour has now, not with the one from before the wait.
            created_at=func.clock_timestamp(),
        )
        place(item, tour)
        if item.starts_at <= utc_now():
            raise UnprocessableError("DATE_IN_PAST", "The tour date must start in the future.")
        if await self.repo.date_exists(tour_id, data.date):
            raise _date_exists()
        self.session.add(item)
        try:
            await refresh_from_price(self.session, tour, utc_now())
            await self.session.commit()
        except IntegrityError as exc:  # another request added the same date first
            await self.session.rollback()
            if violated_constraint(exc) == "uq_tour_dates_tour_id_date":
                raise _date_exists() from exc
            raise
        await self.session.refresh(item)
        return item, tour

    async def update_date(
        self, user: User, date_id: uuid.UUID, data: TourDateUpdate
    ) -> tuple[TourDate, Tour]:
        found = await self.repo.lock_own_date(date_id, provider_id_of(user))
        if found is None:
            raise NotFoundError("Tour date not found.")
        item, tour = found
        self._check_dates_unlocked(tour.status)
        if data.capacity is not None and data.capacity < item.reserved_capacity:
            raise ConflictError(
                "CAPACITY_BELOW_RESERVED",
                "Capacity cannot be lower than the places already reserved.",
                {"requested": data.capacity, "reserved": item.reserved_capacity},
            )
        values = data.model_dump(exclude_unset=True)
        start_time = values.pop("start_time", None)
        if start_time is not None and start_time != item.start_time:
            if item.starts_at <= utc_now():
                raise ConflictError("TOUR_DATE_PASSED", "This date has already started.")
            if await self.repo.dates_with_open_bookings([item.id]):
                raise _has_bookings()
            item.start_time = start_time
            place(item, tour)
            if item.starts_at <= utc_now():
                raise UnprocessableError("DATE_IN_PAST", "The tour date must start in the future.")
        if "price_per_person" in values:
            price = values.pop("price_per_person")
            await set_date_price(self.session, tour, item, price, user.id)
        for field, value in values.items():
            setattr(item, field, value)
        await refresh_from_price(self.session, tour, utc_now())
        await self.session.commit()
        await self.session.refresh(item)
        return item, tour

    # --- helpers ---------------------------------------------------------------

    @staticmethod
    def _check_dates_unlocked(status: TourStatus) -> None:
        if status in DATES_LOCKED:
            raise ConflictError(
                "TOUR_NOT_EDITABLE",
                f"Dates of a tour that is {status.value} cannot be changed.",
                {"status": status.value},
            )

    async def get_editable(
        self, user: User, tour_id: uuid.UUID, *, for_update: bool = True
    ) -> Tour:
        tour = await self.get_own(user, tour_id, for_update=for_update)
        if tour.status not in EDITABLE:
            raise _not_editable(tour.status)
        return tour

    async def _free_slug(self, title: str) -> str:
        while await self.repo.slug_exists(slug := make_slug(title)):
            pass
        return slug

    async def _check_catalog(self, values: dict[str, Any]) -> None:
        catalog = CatalogService(self.session)
        category_id, destination_id = values.get("category_id"), values.get("destination_id")
        if category_id and await catalog.get_active_category_by_id(category_id) is None:
            raise UnprocessableError("INVALID_CATEGORY", "This category is not available.")
        if destination_id and await catalog.get_active_destination_by_id(destination_id) is None:
            raise UnprocessableError("INVALID_DESTINATION", "This destination is not available.")

    async def _reload(self, tour: Tour) -> Tour:
        fresh = await self.repo.get(tour.id)
        assert fresh is not None
        return fresh
