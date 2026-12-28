"""What anonymous visitors see: published tours of approved providers, and nothing else."""

import uuid
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import ColumnElement, Select, exists, literal, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.clock import utc_now
from app.core.db import contains_pattern
from app.core.errors import NotFoundError
from app.core.pagination import decode_cursor, encode_cursor, invalid_cursor
from app.modules.catalog.models import Category, Destination
from app.modules.tours.features import confirmed
from app.modules.tours.models import Tour, TourDate, TourDateStatus, TourStatus
from app.modules.tours.pricing import DATE_PRICE, LISTED_PRICE, bookable, listed_price
from app.modules.tours.repository import CARD_RELATIONS, WITH_RELATIONS
from app.modules.tours.schemas import CENTS, TourFilters, TourSearch, TourSort
from app.modules.users.models import ApprovalStatus, ProviderProfile

_MAX_INT = 2**31 - 1
MAX_DATES_SHOWN = 750  # a little over DATES_AHEAD, for dates from before that limit


def _to_datetime(raw: Any) -> datetime:
    value = datetime.fromisoformat(raw)
    if value.tzinfo is None:
        raise ValueError("naive datetime")
    return value.astimezone(UTC)


def _to_decimal(raw: Any) -> Decimal:
    if not isinstance(raw, str):
        raise ValueError("not a decimal string")
    value = Decimal(raw)
    if not value.is_finite() or not 0 <= value < 10**8:
        raise ValueError("out of range")
    if value != value.quantize(CENTS):
        raise ValueError("too precise")
    return value.quantize(CENTS)


def _to_int(raw: Any) -> int:
    if not isinstance(raw, int) or not 0 <= raw <= _MAX_INT:
        raise ValueError("out of range")
    return raw


@dataclass(frozen=True)
class _Order:
    column: InstrumentedAttribute[Any] | ColumnElement[Any]
    read: Callable[[Tour], Any]  # the column's value of a loaded tour
    descending: bool
    parse: Callable[[Any], Any]  # cursor value back to a column value
    dump: Callable[[Any], Any] = str


_ORDERS = {
    TourSort.newest: _Order(
        Tour.published_at, lambda t: t.published_at, True, _to_datetime, lambda v: v.isoformat()
    ),
    TourSort.price_asc: _Order(LISTED_PRICE, listed_price, False, _to_decimal),
    TourSort.price_desc: _Order(LISTED_PRICE, listed_price, True, _to_decimal),
    TourSort.rating: _Order(Tour.average_rating, lambda t: t.average_rating, True, _to_decimal),
    TourSort.popularity: _Order(Tour.booking_count, lambda t: t.booking_count, True, _to_int, int),
}


def month_bounds(month: str) -> tuple[date, date]:
    """The first day of a month such as "2027-03", and the first day of the next one."""
    year, number = map(int, month.split("-"))
    return date(year, number, 1), date(year + number // 12, number % 12 + 1, 1)


def visible[S: Select[*tuple[Any, ...]]](stmt: S) -> S:
    """Only the tours anyone may see."""
    return stmt.join(ProviderProfile, ProviderProfile.id == Tour.provider_id).where(
        Tour.status == TourStatus.published,
        ProviderProfile.approval_status == ApprovalStatus.approved,
    )


def filtered[S: Select[*tuple[Any, ...]]](stmt: S, params: TourFilters) -> S:
    """What the filters of the list leave of these tours."""
    if params.destination is not None:
        stmt = stmt.where(
            Tour.destination_id.in_(
                select(Destination.id).where(Destination.slug == params.destination)
            )
        )
    if params.category is not None:
        stmt = stmt.where(
            Tour.category_id.in_(select(Category.id).where(Category.slug == params.category))
        )
    # In a month the price is that of a date there, elsewhere the one the list shows.
    price = LISTED_PRICE if params.month is None else DATE_PRICE
    in_price_range = []
    if params.min_price is not None:
        in_price_range.append(params.min_price <= price)
    if params.max_price is not None:
        in_price_range.append(params.max_price >= price)
    if params.min_duration is not None:
        stmt = stmt.where(Tour.duration_days >= params.min_duration)
    if params.max_duration is not None:
        stmt = stmt.where(Tour.duration_days <= params.max_duration)
    if params.group_size is not None:
        stmt = stmt.where(Tour.max_group_size >= params.group_size)
    if params.min_rating is not None:
        stmt = stmt.where(Tour.average_rating >= params.min_rating)
    if params.month is not None:
        first, next_first = month_bounds(params.month)
        stmt = stmt.where(
            exists().where(
                TourDate.tour_id == Tour.id,
                TourDate.date >= first,
                TourDate.date < next_first,
                *bookable(utc_now()),
                *in_price_range,
            )
        )
    else:
        stmt = stmt.where(*in_price_range)
    return stmt


def _listed(stmt: Select[Any], params: TourSearch) -> Select[Any]:
    stmt = filtered(stmt, params)
    if params.q:
        pattern = contains_pattern(params.q)
        places = select(Destination.id).where(Destination.name.ilike(pattern, escape="\\"))
        stmt = stmt.where(
            or_(Tour.title.ilike(pattern, escape="\\"), Tour.destination_id.in_(places))
        )
    if params.features:
        stmt = stmt.where(confirmed(params.features))
    if params.featured is not None:
        stmt = stmt.where(Tour.is_featured == params.featured)
    return stmt


class TourBrowser:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def search(self, params: TourSearch) -> tuple[list[Tour], str | None]:
        order = _ORDERS[params.sort]
        key = tuple_(order.column, Tour.id)
        stmt = _listed(visible(select(Tour)), params).options(*CARD_RELATIONS)
        if params.cursor:
            value, last_id = self._read_cursor(params.cursor, params.sort, order)
            last = tuple_(literal(value, order.column.type), literal(last_id, Tour.id.type))
            stmt = stmt.where(key < last if order.descending else key > last)
        directions = [c.desc() if order.descending else c.asc() for c in (order.column, Tour.id)]
        stmt = stmt.order_by(*directions).limit(params.limit + 1)

        rows = list((await self.session.execute(stmt)).scalars())
        items = rows[: params.limit]
        if len(rows) <= params.limit:
            return items, None
        tail = items[-1]
        value = order.dump(order.read(tail))
        return items, encode_cursor({"s": params.sort.value, "v": value, "id": str(tail.id)})

    async def by_ids(self, ids: Collection[uuid.UUID]) -> list[Tour]:
        """Those that anyone may see, in the order of `ids`, with their features."""
        stmt = visible(select(Tour)).where(Tour.id.in_(ids)).options(*WITH_RELATIONS)
        found = {tour.id: tour for tour in (await self.session.execute(stmt)).scalars()}
        return [found[i] for i in ids if i in found]

    async def get(self, tour_id: uuid.UUID) -> Tour:
        stmt = visible(select(Tour)).where(Tour.id == tour_id).options(*WITH_RELATIONS)
        tour: Tour | None = (await self.session.execute(stmt)).scalar_one_or_none()
        if tour is None:
            raise NotFoundError("Tour not found.")
        return tour

    async def upcoming_dates(self, tour_id: uuid.UUID) -> tuple[Tour, list[TourDate]]:
        """Open dates that haven't started. Fully reserved dates are included with 0 places
        left."""
        tour = await self.get(tour_id)
        stmt = (
            select(TourDate)
            .where(
                TourDate.tour_id == tour_id,
                TourDate.status == TourDateStatus.open,
                TourDate.starts_at > utc_now(),
            )
            .order_by(TourDate.starts_at)
            .limit(MAX_DATES_SHOWN)
        )
        return tour, list((await self.session.execute(stmt)).scalars())

    @staticmethod
    def _read_cursor(cursor: str, sort: TourSort, order: _Order) -> tuple[Any, uuid.UUID]:
        data = decode_cursor(cursor)
        try:
            if data["s"] != sort.value:
                raise ValueError("cursor belongs to another sort order")
            return order.parse(data["v"]), uuid.UUID(str(data["id"]))
        except (KeyError, TypeError, ValueError, OverflowError, InvalidOperation) as exc:
            raise invalid_cursor() from exc
