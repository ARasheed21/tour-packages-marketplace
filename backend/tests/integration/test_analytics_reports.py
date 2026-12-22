"""The reports and what other code may read, with the made-up shop: nothing of the marketplace."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.analytics import ServerEvent
from app.core.db import get_session
from app.core.errors import NotFoundError
from app.gateway import RateLimiter
from app.modules.analytics.api import (
    compare_offers,
    forget_owner,
    read_history,
    read_rollup,
    roll_up_days,
)
from app.modules.analytics.context import AnalyticsContext
from app.modules.analytics.ingest import Ingest
from app.modules.analytics.models import (
    AnalyticsDay,
    AnalyticsEvent,
    AnalyticsHistory,
    AnalyticsRollup,
)
from app.modules.analytics.reports import By, Period, Reports, group_start, share
from app.modules.analytics.rollup import LOCK, roll_up_day
from app.modules.analytics.router import report_router
from tests.fixtures.shop_analytics import (
    CHAIR,
    FOREIGN,
    LAMP,
    OTHER_SHOP,
    SHOP,
    Ordered,
    Shelf,
    ShelfValues,
    shop_context,
)

Sessions = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 12, 22, 15, 0, tzinfo=UTC)
TODAY = NOW.date()
WEEK = Period(TODAY - timedelta(days=6), TODAY)
OWNERS = {LAMP: SHOP, CHAIR: SHOP, FOREIGN: OTHER_SHOP}


@pytest.fixture
def maker(db_session: AsyncSession) -> Sessions:
    return async_sessionmaker(
        bind=db_session.bind, join_transaction_mode="create_savepoint", expire_on_commit=False
    )


@pytest.fixture
def ctx() -> AnalyticsContext:
    return shop_context(NOW)


async def visits(
    session: AsyncSession,
    count: int,
    *names: str,
    product: UUID | None = LAMP,
    day: date = TODAY,
    channel: str = "direct",
    **props: Any,
) -> None:
    """So many visits, each with all these events."""
    rows = [
        {
            "id": uuid4(),
            "day": day,
            "name": name,
            "occurred_at": datetime(day.year, day.month, day.day, 12, tzinfo=UTC),
            "source": "web",
            "visit": visit,
            "owner_id": OWNERS[product] if product else None,
            "subject_id": product,
            "channel": channel,
            "device": "phone",
            "props": props,
        }
        for visit in (uuid4().bytes[:12] for _ in range(count))
        for name in names
    ]
    await session.execute(insert(AnalyticsEvent), rows)
    await session.commit()


async def order(
    session: AsyncSession, ctx: AnalyticsContext, value: str, product: UUID = LAMP
) -> None:
    props = Ordered(pieces=1, value=Decimal(value))
    await Ingest(session, ctx).server(ServerEvent("order_placed", NOW, product, props))
    await session.commit()


# --- the numbers ----------------------------------------------------------------------


async def test_the_overview_of_one_owner_and_of_everybody(
    db_session: AsyncSession, ctx: AnalyticsContext
) -> None:
    await visits(db_session, 3, "product_seen", "product_seen")
    await visits(db_session, 2, "product_seen", day=TODAY - timedelta(days=2))
    await visits(db_session, 4, "product_seen", product=FOREIGN)
    await order(db_session, ctx, "100.00")
    await order(db_session, ctx, "50.50", CHAIR)
    await order(db_session, ctx, "7.00", FOREIGN)
    await roll_up_day(db_session, ctx.config, TODAY - timedelta(days=2), NOW)

    own = await Reports(db_session, ctx, SHOP).overview(WEEK, "day")
    assert {f.name: f.value for f in own.figures} == {"visits": 5, "views": 8, "orders": 2}
    assert [(m.currency, m.amount) for m in own.value] == [("USD", Decimal("150.50"))]
    assert [p.start for p in own.series] == [WEEK.first + timedelta(days=n) for n in range(7)]
    assert [p.values["visits"] for p in own.series] == [0, 0, 0, 0, 2, 0, 3]

    everybody = await Reports(db_session, ctx, None).overview(WEEK, "day")
    assert {f.name: f.value for f in everybody.figures} == {"visits": 9, "views": 12, "orders": 3}
    assert everybody.value[0].amount == Decimal("157.50")


async def test_the_days_before_count_only_if_they_were_counted(
    db_session: AsyncSession, ctx: AnalyticsContext, maker: Sessions
) -> None:
    before = TODAY - timedelta(days=10)
    await visits(db_session, 5, "product_seen", day=before)
    await visits(db_session, 2, "product_seen")
    await roll_up_days(maker, ctx, NOW, limit=20)
    reports = Reports(db_session, ctx, SHOP)
    # Counting began on the 12th; the week before this one began on the 9th.
    unknown = await reports.overview(WEEK, "day")
    assert unknown.counting_since == before
    assert [f.previous for f in unknown.figures] == [None, None, None]
    five = await reports.overview(Period(TODAY - timedelta(days=4), TODAY), "day")
    assert [(f.value, f.previous) for f in five.figures] == [(2, 0), (2, 0), (0, 0)]
    six = Period(TODAY - timedelta(days=5), TODAY)
    assert six.previous == Period(TODAY - timedelta(days=11), TODAY - timedelta(days=6))
    assert (await reports.overview(six, "day")).figures[0].previous is None


@pytest.mark.parametrize(
    ("by", "starts"),
    [
        # The first group is only the part of it that is in the period.
        ("week", ["2026-11-25", "2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21"]),
        ("month", ["2026-11-25", "2026-12-01"]),
    ],
)
async def test_weeks_and_months(
    db_session: AsyncSession, ctx: AnalyticsContext, by: By, starts: list[str]
) -> None:
    await visits(db_session, 2, "product_seen", day=TODAY - timedelta(days=1))
    await visits(db_session, 1, "product_seen")
    report = await Reports(db_session, ctx, SHOP).overview(Period(date(2026, 11, 25), TODAY), by)
    assert [p.start.isoformat() for p in report.series] == starts
    assert [p.values["visits"] for p in report.series] == [0] * (len(starts) - 1) + [3]


def test_where_groups_begin() -> None:
    assert group_start(date(2027, 1, 3), "week") == date(2026, 12, 28)  # a Sunday
    assert group_start(date(2026, 12, 31), "month") == date(2026, 12, 1)
    assert group_start(TODAY, "day") == TODAY


def test_shares() -> None:
    assert [share(5, 19), share(0, 0)] == [None, None]
    assert [share(5, 20), share(0, 20), share(1, 30)] == [0.25, 0.0, 0.0333]
    assert share(25, 20) == 1.0


async def test_an_empty_service(db_session: AsyncSession, ctx: AnalyticsContext) -> None:
    reports = Reports(db_session, ctx, None)
    overview = await reports.overview(WEEK, "day")
    assert ([f.value for f in overview.figures], overview.value) == ([0, 0, 0], [])
    assert (await reports.subjects(WEEK)).items == []
    assert [(s.visits, s.share) for s in (await reports.funnel(WEEK, None)).steps] == [
        (0, None),
        (0, None),
    ]
    assert [d.groups for d in (await reports.traffic(WEEK)).dimensions] == [[], []]
    demand = await reports.demand(WEEK)
    assert (demand.searches, demand.refusals) == (0, [])


async def test_the_list_of_subjects(db_session: AsyncSession, ctx: AnalyticsContext) -> None:
    await visits(db_session, 5, "product_seen", "basket_filled")
    await visits(db_session, 15, "product_seen")
    await visits(db_session, 30, "product_seen", product=FOREIGN)
    await visits(db_session, 4, "product_seen", product=CHAIR)
    await order(db_session, ctx, "20.00")
    await order(db_session, ctx, "30.00")

    own = await Reports(db_session, ctx, SHOP).subjects(WEEK)
    assert [(i.subject_id, i.label) for i in own.items] == [(LAMP, "Lamp"), (CHAIR, None)]
    lamp, chair = own.items
    assert [(s.event, s.optional, s.visits, s.share) for s in lamp.steps] == [
        ("product_seen", False, 20, 1.0),
        ("basket_filled", True, 5, 0.25),
    ]
    assert [s.share for s in chair.steps] == [None, None]
    assert (lamp.figures["orders"], chair.figures["orders"]) == (2, 0)
    assert ([m.amount for m in lamp.value], chair.value) == ([Decimal("50.00")], [])
    everybody = await Reports(db_session, ctx, None).subjects(WEEK)
    assert (everybody.total, everybody.items[0].subject_id) == (3, FOREIGN)


async def test_the_funnel(db_session: AsyncSession, ctx: AnalyticsContext) -> None:
    await visits(db_session, 20, "product_seen", "basket_filled")
    await visits(db_session, 20, "product_seen", product=CHAIR)
    await visits(db_session, 60, "product_seen", product=FOREIGN)

    async def steps(owner: UUID | None, product: UUID | None = None) -> list[Any]:
        report = await Reports(db_session, ctx, owner).funnel(WEEK, product)
        return [(s.visits, s.share) for s in report.steps]

    assert await steps(SHOP) == [(40, 1.0), (20, 0.5)]
    assert await steps(SHOP, CHAIR) == [(20, 1.0), (0, 0.0)]
    assert await steps(None) == [(100, 1.0), (20, 0.2)]
    assert await steps(None, FOREIGN) == [(60, 1.0), (0, 0.0)]
    for owner, product in ((SHOP, FOREIGN), (SHOP, uuid4()), (None, uuid4())):
        with pytest.raises(NotFoundError):
            await steps(owner, product)


async def test_small_groups_of_visitors_are_not_named(
    db_session: AsyncSession, ctx: AnalyticsContext
) -> None:
    await visits(db_session, 5, "product_seen", channel="search")
    await visits(db_session, 4, "product_seen", channel="social")
    await visits(db_session, 2, "product_seen", channel="other")
    report = await Reports(db_session, ctx, None).traffic(WEEK)
    channel, device = report.dimensions
    assert (channel.dimension, device.dimension) == ("channel", "device")
    assert [(g.value, g.visits) for g in channel.groups] == [("search", {"product_seen": 5})]
    assert channel.small_groups == {"product_seen": 6}
    assert "social" not in report.model_dump_json()
    assert ([g.value for g in device.groups], device.small_groups) == (["phone"], None)


async def test_what_people_look_for(db_session: AsyncSession, ctx: AnalyticsContext) -> None:
    await visits(db_session, 3, "looked_for", product=None, shelf="lamps", found=True)
    await visits(db_session, 1, "looked_for", product=None, shelf="lamps", found=False)
    await visits(db_session, 2, "looked_for", product=None, shelf=None, found=False)
    await visits(db_session, 2, "basket_refused", why="sold_out")
    await visits(db_session, 1, "basket_refused", product=FOREIGN, why="closed")
    report = await Reports(db_session, ctx, None).demand(WEEK)
    assert (report.searches, report.empty) == (6, 3)
    [shelf] = report.lists
    assert [(g.value, g.searches, g.empty) for g in shelf.groups] == [("lamps", 4, 1), (None, 2, 2)]
    assert [(r.reason, r.events) for r in report.refusals] == [("sold_out", 2), ("closed", 1)]


# --- how fresh they are -----------------------------------------------------------------


async def _views(session: AsyncSession, at: datetime, period: Period = WEEK) -> int:
    report = await Reports(session, shop_context(at), SHOP).overview(period, "day")
    return report.figures[1].value


async def test_today_is_computed_again_after_five_minutes(db_session: AsyncSession) -> None:
    await visits(db_session, 1, "product_seen")
    assert await _views(db_session, NOW) == 1
    await visits(db_session, 1, "product_seen")
    assert await _views(db_session, NOW + timedelta(minutes=5)) == 1
    assert await _views(db_session, NOW + timedelta(minutes=5, seconds=1)) == 2


async def test_yesterday_is_computed_again_until_its_last_events_arrived(
    db_session: AsyncSession,
) -> None:
    await visits(db_session, 1, "product_seen")
    assert await _views(db_session, NOW) == 1
    await visits(db_session, 1, "product_seen")
    tomorrow = datetime(2026, 12, 23, 9, tzinfo=UTC)
    assert await _views(db_session, tomorrow) == 2
    [day] = await db_session.scalars(select(AnalyticsDay).where(AnalyticsDay.day == TODAY))
    assert (day.rolled_at, day.closed_at) == (tomorrow, None)
    await visits(db_session, 1, "product_seen")  # too late to come from a browser
    assert await _views(db_session, tomorrow + timedelta(hours=1)) == 2


async def test_a_report_never_closes_a_day_or_touches_an_old_one(
    db_session: AsyncSession, ctx: AnalyticsContext, maker: Sessions
) -> None:
    """Days close in order, in the scheduled job. After a pause of it, a report about today
    must not make it skip the days between."""
    old = TODAY - timedelta(days=5)
    await visits(db_session, 1, "product_seen", day=old)
    await visits(db_session, 1, "product_seen")
    assert await _views(db_session, NOW) == 1
    assert await db_session.get(AnalyticsDay, old) is None
    assert await roll_up_days(maker, ctx, NOW) == 6
    assert await _views(db_session, NOW) == 2


async def test_a_day_that_is_being_computed_is_not_waited_for(sessions: Sessions) -> None:
    async with sessions() as session:
        await visits(session, 1, "product_seen")
    async with sessions() as busy, sessions() as reader:
        await busy.execute(select(_lock(TODAY)))
        assert await _views(reader, NOW) == 0
        await busy.rollback()
        assert await _views(reader, NOW) == 1


def _lock(day: date) -> Any:
    return func.pg_advisory_xact_lock(LOCK, day.toordinal())


# --- the routes in another app -------------------------------------------------------------


@pytest.fixture
async def shop(db_session: AsyncSession, ctx: AnalyticsContext) -> AsyncIterator[AsyncClient]:
    async def own() -> UUID:
        return SHOP

    async def staff() -> None:
        return None

    app = FastAPI()
    app.include_router(report_router("/shop", "shop", own, everything=False))
    app.include_router(
        report_router("/staff", "staff", staff, subjects="products", everything=True)
    )
    app.include_router(report_router("/broken", "broken", staff, everything=False))
    app.state.analytics = ctx
    app.state.rate_limiter = RateLimiter(enabled=False)
    app.dependency_overrides[get_session] = lambda: db_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://shop") as client:
        yield client


async def test_the_routes_work_in_another_app(shop: AsyncClient, db_session: AsyncSession) -> None:
    await visits(db_session, 1, "product_seen")
    await visits(db_session, 1, "product_seen", product=FOREIGN)
    r = await shop.get("/shop/subjects", params={"owner_id": str(OTHER_SHOP)})
    assert [i["label"] for i in r.json()["items"]] == ["Lamp"]
    r = await shop.get("/staff/products")
    body = r.json()
    assert (body["total"], body["first_day"], body["last_day"]) == (2, "2026-11-23", "2026-12-22")
    assert (await shop.get("/shop/traffic")).status_code == 404
    assert (await shop.get("/staff/traffic")).status_code == 200
    with pytest.raises(RuntimeError, match="must name an owner"):
        await shop.get("/broken/overview")


# --- for the pricing engine ------------------------------------------------------------------


async def test_reading_totals(db_session: AsyncSession, ctx: AnalyticsContext) -> None:
    facts = {"price": "50.00", "currency": "USD", "stock": 3, "price_current": True}
    await visits(db_session, 2, "product_seen", **facts)
    await visits(db_session, 1, "product_seen", product=FOREIGN, **facts)
    await order(db_session, ctx, "20.00")
    await roll_up_day(db_session, ctx.config, TODAY, NOW)
    [row] = await read_rollup(db_session, "prices", [LAMP], TODAY, TODAY)
    assert (row.day, row.event, row.owner_id, row.subject_id) == (TODAY, "product_seen", SHOP, LAMP)
    assert (row.dims, row.events, row.visits, row.value) == (
        {"price": "50.00", "supply": "1-4"},
        2,
        2,
        None,
    )
    assert len(await read_rollup(db_session, "prices", None, TODAY, TODAY)) == 2
    [sales] = await read_rollup(db_session, "sales", [LAMP], TODAY, TODAY)
    assert (sales.value, sales.visits) == (Decimal("20.00"), 0)
    assert await read_rollup(db_session, "prices", [], TODAY, TODAY) == []
    yesterday = TODAY - timedelta(days=1)
    assert await read_rollup(db_session, "prices", None, yesterday, yesterday) == []


async def test_reading_the_history(db_session: AsyncSession, maker: Sessions) -> None:
    item, gone = sorted([uuid4(), uuid4()])
    shelf = Shelf({item: ShelfValues(price=Decimal("50")), gone: ShelfValues(price=Decimal("9"))})
    ctx = shop_context(NOW, history=(shelf,))
    await compare_offers(maker, ctx, NOW)
    later = NOW + timedelta(hours=2)
    shelf.items = {item: ShelfValues(price=Decimal("60"))}
    await compare_offers(maker, ctx, later)

    rows = await read_history(db_session, "product", [LAMP], NOW)
    assert [(r.item_id, r.values["price"], r.valid_from, r.valid_to) for r in rows] == [
        (item, "50.00", NOW, later),
        (item, "60.00", later, None),
        (gone, "9.00", NOW, later),
    ]
    assert [r.values["price"] for r in await read_history(db_session, "product", None, later)] == [
        "60.00"
    ]
    assert await read_history(db_session, "product", [CHAIR], NOW) == []


async def test_forgetting_an_owner(db_session: AsyncSession, maker: Sessions) -> None:
    ctx = shop_context(NOW, history=(Shelf({uuid4(): ShelfValues(price=Decimal("50"))}),))
    await visits(db_session, 1, "product_seen")
    await visits(db_session, 1, "product_seen", product=FOREIGN)
    await roll_up_day(db_session, ctx.config, TODAY, NOW)
    await compare_offers(maker, ctx, NOW)
    assert await forget_owner(db_session, SHOP) > 2
    for model in (AnalyticsEvent, AnalyticsRollup, AnalyticsHistory):
        owners = set(await db_session.scalars(select(model.owner_id)))
        assert SHOP not in owners
    [site] = await read_rollup(db_session, "everything", None, TODAY, TODAY)
    assert (site.events, site.owner_id) == (2, None)
    assert await _views(db_session, NOW) == 0
