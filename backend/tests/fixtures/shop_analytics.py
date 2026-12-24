"""A made-up web shop. The analytics module runs with it in the tests, without anything of the
marketplace: that is what shows it can move to another project."""

from collections.abc import Collection, Sequence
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
    DemandSpec,
    EventProps,
    EventSpec,
    Figure,
    FunnelStep,
    HistoryItem,
    Price,
    ReportSpec,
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


class Looked(EventProps):
    shelf: Literal["lamps", "chairs"] | None = None
    found: bool


class Refused(EventProps):
    why: Literal["sold_out", "closed"]


class Ordered(EventProps):
    pieces: int
    value: Price


_COUNTED = ("product_seen", "basket_filled", "order_placed")
_FIGURES = (
    Figure("visits", "product_seen", "visits"),
    Figure("views", "product_seen"),
    Figure("orders", "order_placed"),
)

SHOP_CONFIG = AnalyticsConfig(
    events=(
        EventSpec("product_seen", "web", ProductSeen, subject=True, shown=("price",)),
        EventSpec("order_sent", "web"),
        EventSpec("order_placed", "server", Ordered, subject=True),
        EventSpec("looked_for", "web", Looked),
        EventSpec("basket_filled", "web", subject=True),
        EventSpec("basket_refused", "web", Refused, subject=True),
    ),
    cross_checks=(CrossCheck(web="order_sent", server="order_placed"),),
    facts=ProductFacts,
    buckets={"supply": Buckets("stock", (1, 5, 20))},
    reports=ReportSpec(
        site="everything",
        owner="shops",
        subject="products",
        site_figures=_FIGURES,
        owner_figures=_FIGURES,
        funnel=(FunnelStep("product_seen"), FunnelStep("basket_filled", optional=True)),
        value="sales",
        value_event="order_placed",
        traffic="sources",
        demand=DemandSpec("searches", by=("shelf",), empty=("found", "false")),
        refusals="refusals",
    ),
    rollups=(
        RollupSpec("everything", events=_COUNTED, detailed=False),
        RollupSpec("shops", events=_COUNTED, by="owner", detailed=False),
        RollupSpec("products", events=_COUNTED, by="subject"),
        RollupSpec(
            "sales", events=("order_placed",), by="subject", dims=("currency",), value="value"
        ),
        RollupSpec("searches", events=("looked_for",), dims=("shelf", "found")),
        RollupSpec("refusals", events=("basket_refused",), by="subject", dims=("why",)),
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

    async def known(self, session: AsyncSession, prop: str, values: Collection[str]) -> set[str]:
        return set(values)

    async def labels(self, session: AsyncSession, ids: Collection[UUID]) -> dict[UUID, str]:
        names = {LAMP: "Lamp", FOREIGN: "Foreign lamp"}  # the chair was deleted
        return {i: names[i] for i in ids if i in names}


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
