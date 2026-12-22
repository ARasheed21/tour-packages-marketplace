"""A made-up web shop. The analytics module runs with it in the tests, without anything of the
marketplace: that is what shows it can move to another project."""

from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import Request
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.analytics import (
    AnalyticsConfig,
    Buckets,
    CrossCheck,
    EventProps,
    EventSpec,
    HistoryItem,
    Price,
    RollupSpec,
    Subject,
    SubjectRef,
    VisitContext,
)
from app.modules.analytics.context import AnalyticsContext

SHOP, OTHER_SHOP = uuid4(), uuid4()
LAMP, CHAIR, HIDDEN, FOREIGN = uuid4(), uuid4(), uuid4(), uuid4()
OWNERS = {LAMP: SHOP, CHAIR: SHOP, HIDDEN: SHOP, FOREIGN: OTHER_SHOP}


class ProductFacts(EventProps):
    price: Price
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    stock: int


class ProductSeen(EventProps):
    price: Price


class Ordered(EventProps):
    pieces: int
    value: Price


SHOP_CONFIG = AnalyticsConfig(
    events=(
        EventSpec("product_seen", "web", ProductSeen, subject=True, shown=("price",)),
        EventSpec("order_sent", "web"),
        EventSpec("order_placed", "server", Ordered, subject=True),
    ),
    cross_checks=(CrossCheck(web="order_sent", server="order_placed"),),
    facts=ProductFacts,
    buckets={"supply": Buckets("stock", (1, 5, 20))},
    rollups=(
        RollupSpec("shops", events=("product_seen", "order_placed"), by="owner", detailed=False),
        RollupSpec("products", events=("product_seen",), by="subject"),
        RollupSpec(
            "prices",
            events=("product_seen",),
            by="subject",
            dims=("price", "supply"),
            current=("price",),
        ),
        RollupSpec(
            "orders", events=("order_placed",), by="owner", dims=("currency",), value="value"
        ),
        RollupSpec("sources", events=("product_seen",), dims=("channel", "device"), separate=True),
    ),
)


class Products:
    """The shop's products, in memory."""

    def __init__(self) -> None:
        self.facts: dict[UUID, dict[str, Any]] = {
            product: {"price": "50.00", "currency": "USD", "stock": 3} for product in OWNERS
        }

    async def resolve(
        self, session: AsyncSession, refs: Sequence[SubjectRef], *, public_only: bool
    ) -> dict[SubjectRef, Subject]:
        return {
            ref: Subject(
                ref.subject_id,
                OWNERS[ref.subject_id],
                ProductFacts.model_validate(self.facts[ref.subject_id]),
            )
            for ref in refs
            if ref.subject_id in OWNERS and not (public_only and ref.subject_id == HIDDEN)
        }


class ShelfValues(EventProps):
    price: Price
    state: Literal["new", "used"] = "new"


class Shelf:
    """What the shop sells now, in memory."""

    kind = "product"

    def __init__(self, items: dict[UUID, ShelfValues] | None = None) -> None:
        self.items = items or {}

    async def current(
        self, session: AsyncSession, *, after: UUID | None, limit: int
    ) -> Sequence[HistoryItem]:
        ids = sorted(i for i in self.items if after is None or i > after)[:limit]
        return [HistoryItem(i, LAMP, SHOP, self.items[i]) for i in ids]


def from_request(request: Request) -> VisitContext:
    assert request.client is not None
    return VisitContext(request.client.host, request.headers.get("User-Agent", ""))


class Counts:
    """Metrics, for the tests to read."""

    def __init__(self) -> None:
        self.seen: dict[tuple[str, str], int] = {}

    def analytics(self, source: str, outcome: str, count: int = 1) -> None:
        self.seen[source, outcome] = self.seen.get((source, outcome), 0) + count


def shop_context(now: datetime, **values: Any) -> AnalyticsContext:
    return AnalyticsContext(
        config=SHOP_CONFIG,
        subjects=values.pop("subjects", None) or Products(),
        request_context=from_request,
        metrics=values.pop("metrics", None) or Counts(),
        clock=lambda: now,
        **values,
    )
