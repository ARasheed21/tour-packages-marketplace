"""The analytics module on its own, with a made-up shop (tests/fixtures/shop_analytics.py)."""

import asyncio
import hashlib
import json
import re
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.analytics import ServerEvent, VisitContext
from app.core.db import Base, get_session
from app.gateway import RateLimiter
from app.modules.analytics import rollup as rollup_module
from app.modules.analytics.context import AnalyticsContext
from app.modules.analytics.health import TABLES, health
from app.modules.analytics.history import compare_offers
from app.modules.analytics.ingest import Ingest
from app.modules.analytics.models import (
    AnalyticsCursor,
    AnalyticsDay,
    AnalyticsDrop,
    AnalyticsEvent,
    AnalyticsHistory,
    AnalyticsRollup,
    AnalyticsSalt,
)
from app.modules.analytics.retention import clean_up, months_before
from app.modules.analytics.rollup import open_days, roll_up_day, roll_up_days
from app.modules.analytics.router import router
from app.modules.analytics.schemas import EventIn
from app.modules.analytics.visits import Salts
from tests.fixtures.shop_analytics import (
    CHAIR,
    FOREIGN,
    HIDDEN,
    LAMP,
    OTHER_SHOP,
    SHOP,
    Counts,
    Ordered,
    Products,
    Shelf,
    ShelfValues,
    shop_context,
)

Sessions = async_sessionmaker[AsyncSession]
BROWSER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/143 Safari/537"
NOW = datetime(2026, 12, 22, 15, 0, tzinfo=UTC)
TODAY = NOW.date()
SCHEMA = Path(__file__).resolve().parents[3] / "docs" / "analytics" / "schema.sql"


@pytest.fixture
def maker(db_session: AsyncSession) -> Sessions:
    """Sessions that see the test's rows and roll back with them."""
    return async_sessionmaker(
        bind=db_session.bind, join_transaction_mode="create_savepoint", expire_on_commit=False
    )


def seen(product: UUID | None = LAMP, price: str = "50.00", **values: Any) -> EventIn:
    return EventIn(
        **{
            "id": uuid4(),
            "name": "product_seen",
            "subject_id": product,
            "props": {"price": price},
            "age_ms": 0,
        }
        | values
    )


async def send(
    maker: Sessions,
    ctx: AnalyticsContext,
    *events: EventIn,
    address: str = "203.0.113.7",
    agent: str = BROWSER,
    referrer: str | None = None,
) -> None:
    async with maker() as session:
        await Ingest(session, ctx).web(events, VisitContext(address, agent, "EG"), referrer)


async def order(maker: Sessions, ctx: AnalyticsContext, value: str, at: datetime = NOW) -> str:
    async with maker() as session, session.begin():
        props = Ordered(pieces=1, value=Decimal(value))
        return await Ingest(session, ctx).server(ServerEvent("order_placed", at, LAMP, props))


async def rows(maker: Sessions, model: Any, *where: Any) -> list[Any]:
    async with maker() as session:
        return list((await session.scalars(select(model).where(*where))).all())


def outcomes(ctx: AnalyticsContext) -> dict[tuple[str, str], int]:
    assert isinstance(ctx.metrics, Counts)
    return ctx.metrics.seen


# --- collecting ---------------------------------------------------------------------


async def test_an_event_is_stored_with_what_the_server_knows(maker: Sessions) -> None:
    ctx = shop_context(NOW)
    await send(maker, ctx, seen(age_ms=60_000), referrer="www.google.com")
    [event] = await rows(maker, AnalyticsEvent)
    assert (event.name, event.source, event.subject_id, event.owner_id) == (
        "product_seen",
        "web",
        LAMP,
        SHOP,
    )
    assert event.occurred_at == NOW - timedelta(minutes=1)
    assert (event.day, event.country, event.device, event.channel) == (
        TODAY,
        "EG",
        "computer",
        "search",
    )
    assert event.props == {
        "price": "50.00",
        "currency": "USD",
        "stock": 3,
        "price_current": True,
    }
    assert outcomes(ctx) == {("web", "stored"): 1}


async def test_an_old_price_is_kept_and_marked(maker: Sessions) -> None:
    await send(maker, shop_context(NOW), seen(price="45"))
    [event] = await rows(maker, AnalyticsEvent)
    assert (event.props["price"], event.props["price_current"]) == ("45.00", False)


async def test_why_events_are_dropped(maker: Sessions) -> None:
    ctx = shop_context(NOW)
    await send(
        maker,
        ctx,
        seen(name="made_up"),
        seen(name="order_placed"),  # only the server says so
        seen(props={}),
        seen(props={"price": "50.00", "note": "my phone is 0100"}),
        seen(product=None),
        seen(product=uuid4()),
        seen(product=HIDDEN),
        seen(age_ms=3_600_001),
        seen(age_ms=2**53),
    )
    assert outcomes(ctx) == {
        ("web", "unknown"): 2,
        ("web", "invalid"): 3,
        ("web", "subject"): 2,
        ("web", "late"): 2,
    }
    assert await rows(maker, AnalyticsEvent) == []


async def test_robots_are_not_counted(maker: Sessions) -> None:
    ctx = shop_context(NOW)
    await send(maker, ctx, seen(), agent="Googlebot/2.1")
    assert outcomes(ctx) == {("web", "bot"): 1}
    assert await rows(maker, AnalyticsEvent) == []


async def test_switched_off_nothing_is_stored(maker: Sessions) -> None:
    ctx = shop_context(NOW, enabled=False, history=(Shelf({uuid4(): _values()}),))
    await send(maker, ctx, seen(), seen())
    assert outcomes(ctx) == {("web", "off"): 2}
    assert await compare_offers(maker, ctx, NOW) == 0
    for model in (AnalyticsEvent, AnalyticsSalt, AnalyticsHistory, AnalyticsDrop):
        assert await rows(maker, model) == []


async def test_a_repeated_event_counts_once(maker: Sessions) -> None:
    ctx = shop_context(NOW)
    event = seen()
    await send(maker, ctx, event, event)
    await send(maker, ctx, event)
    assert len(await rows(maker, AnalyticsEvent)) == 1
    assert outcomes(ctx) == {("web", "stored"): 1, ("web", "duplicate"): 2}


async def test_an_event_from_before_midnight_uses_that_days_secret(maker: Sessions) -> None:
    before = datetime(2026, 12, 21, 23, 59, tzinfo=UTC)
    await send(maker, shop_context(before), seen())
    after = shop_context(before + timedelta(minutes=2))  # another process: nothing in memory
    await send(maker, after, seen(age_ms=120_000), seen())
    events = await rows(maker, AnalyticsEvent)
    codes: dict[date, set[bytes]] = {}
    for event in events:
        codes.setdefault(event.day, set()).add(event.visit)
    yesterday, today = codes[date(2026, 12, 21)], codes[TODAY]
    assert (len(yesterday), len(today)) == (1, 1)
    assert yesterday != today


async def test_two_processes_that_start_at_once_share_a_secret(sessions: Sessions) -> None:
    async def first_call() -> bytes:
        async with sessions() as session:
            salt = await Salts().get(session, TODAY)
            await session.commit()
            return salt

    assert len(set(await asyncio.gather(*(first_call() for _ in range(5))))) == 1


async def test_a_business_event_that_comes_too_late_is_dropped(maker: Sessions) -> None:
    ctx = shop_context(NOW)
    assert await order(maker, ctx, "10.00", NOW - timedelta(days=2)) == "stored"
    # Three days ago ended 63 hours ago: its totals are final.
    assert await order(maker, ctx, "10.00", NOW - timedelta(days=3)) == "late"


async def test_the_endpoint_works_in_another_app(db_session: AsyncSession) -> None:
    """No marketplace here: a bare app with the module's router."""
    app = FastAPI()
    app.include_router(router)
    app.state.analytics = ctx = shop_context(NOW)
    app.state.rate_limiter = RateLimiter(enabled=False)
    app.dependency_overrides[get_session] = lambda: db_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://shop") as client:
        body = {"events": [seen().model_dump(mode="json")]}
        r = await client.post("/analytics/events", json=body, headers={"User-Agent": BROWSER})
    assert (r.status_code, r.content) == (204, b"")
    assert outcomes(ctx) == {("web", "stored"): 1}


# --- daily totals -------------------------------------------------------------------


async def _totals(maker: Sessions, name: str, *where: Any) -> dict[tuple[Any, ...], Any]:
    found = await rows(maker, AnalyticsRollup, AnalyticsRollup.rollup == name, *where)
    return {
        (r.event, r.owner_id, r.subject_id, tuple(sorted(r.dims.items()))): (
            r.events,
            r.visits,
            r.value,
        )
        for r in found
    }


async def _busy_day(maker: Sessions, ctx: AnalyticsContext) -> None:
    """Visitor 1 sees the lamp twice and the chair, visitor 2 the lamp at an old price, and
    visitor 3 a product of another shop. Two orders."""
    await send(maker, ctx, seen(), seen(), seen(CHAIR), address="203.0.113.1")
    await send(maker, ctx, seen(price="45.00"), address="203.0.113.2", referrer="t.co")
    await send(maker, ctx, seen(FOREIGN), address="203.0.113.3")
    await order(maker, ctx, "100.00")
    await order(maker, ctx, "50.50")


async def test_the_totals_of_a_day(maker: Sessions) -> None:
    ctx = shop_context(NOW)
    await _busy_day(maker, ctx)
    assert await roll_up_days(maker, ctx, NOW) == 1

    # A visit that saw two products counts once for the shop.
    assert await _totals(maker, "shops") == {
        ("product_seen", SHOP, None, ()): (4, 2, None),
        ("product_seen", OTHER_SHOP, None, ()): (1, 1, None),
        ("order_placed", SHOP, None, ()): (2, 0, None),
    }
    assert await _totals(maker, "products") == {
        ("product_seen", SHOP, LAMP, ()): (3, 2, None),
        ("product_seen", SHOP, CHAIR, ()): (1, 1, None),
        ("product_seen", OTHER_SHOP, FOREIGN, ()): (1, 1, None),
        ("order_placed", SHOP, LAMP, ()): (2, 0, None),
    }
    # The old price is left out.
    dims = (("price", "50.00"), ("supply", "1-4"))
    assert await _totals(maker, "prices") == {
        ("product_seen", SHOP, LAMP, dims): (2, 1, None),
        ("product_seen", SHOP, CHAIR, dims): (1, 1, None),
        ("product_seen", OTHER_SHOP, FOREIGN, dims): (1, 1, None),
    }
    assert await _totals(maker, "orders") == {
        ("order_placed", SHOP, None, (("currency", "USD"),)): (2, 0, Decimal("150.50"))
    }
    # One dimension at a time.
    assert await _totals(maker, "sources") == {
        ("product_seen", None, None, (("channel", "direct"),)): (4, 2, None),
        ("product_seen", None, None, (("channel", "social"),)): (1, 1, None),
        ("product_seen", None, None, (("device", "computer"),)): (5, 3, None),
    }
    [day] = await rows(maker, AnalyticsDay)
    assert (day.day, day.events, day.closed_at) == (TODAY, 7, None)


async def test_the_key_can_be_made_outside_the_database(maker: Sessions) -> None:
    ctx = shop_context(NOW)
    await send(maker, ctx, seen())
    await roll_up_days(maker, ctx, NOW)
    [row] = await rows(maker, AnalyticsRollup, AnalyticsRollup.rollup == "products")
    identity = json.dumps([str(SHOP), str(LAMP), {}])
    assert row.key == hashlib.sha256(identity.encode()).digest()[:16]


async def test_computing_again_gives_the_same_rows(maker: Sessions) -> None:
    ctx = shop_context(NOW)
    await _busy_day(maker, ctx)
    await roll_up_days(maker, ctx, NOW)

    async def everything() -> list[tuple[Any, ...]]:
        async with maker() as session:
            table = AnalyticsRollup.__table__
            found = await session.execute(select(table).order_by(table.c.rollup, table.c.key))
            return [tuple(row) for row in found]

    first = await everything()
    await roll_up_days(maker, ctx, NOW)
    assert await everything() == first


async def test_the_value_below_the_first_bucket_has_none(maker: Sessions) -> None:
    products = Products()
    products.facts[LAMP]["stock"] = 0
    products.facts[CHAIR]["stock"] = 20
    ctx = shop_context(NOW, subjects=products)
    await send(maker, ctx, seen(), seen(CHAIR))
    await roll_up_days(maker, ctx, NOW)
    supply = {
        r.subject_id: r.dims["supply"]
        for r in await rows(maker, AnalyticsRollup, AnalyticsRollup.rollup == "prices")
    }
    assert supply == {LAMP: None, CHAIR: "20+"}


async def test_very_busy_visits_are_left_out(
    maker: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rollup_module, "MAX_VISIT_EVENTS", 3)
    ctx = shop_context(NOW)
    await send(maker, ctx, *(seen() for _ in range(4)), address="203.0.113.1")
    await send(maker, ctx, *(seen() for _ in range(3)), address="203.0.113.2")
    await order(maker, ctx, "10.00")
    await roll_up_days(maker, ctx, NOW)
    totals = await _totals(maker, "shops")
    assert totals["product_seen", SHOP, None, ()] == (3, 1, None)
    assert totals["order_placed", SHOP, None, ()] == (1, 0, None)


async def test_two_runs_at_once_give_one_set_of_totals(sessions: Sessions) -> None:
    ctx = shop_context(NOW)
    await _busy_day(sessions, ctx)
    await asyncio.gather(*(roll_up_days(sessions, ctx, NOW) for _ in range(4)))
    assert (await _totals(sessions, "shops"))["product_seen", SHOP, None, ()] == (4, 2, None)
    assert len(await rows(sessions, AnalyticsRollup)) == 17


async def _seen_on(maker: Sessions, day: date, count: int = 1) -> None:
    noon = datetime(day.year, day.month, day.day, 12, tzinfo=UTC)
    await send(maker, shop_context(noon), *(seen() for _ in range(count)))


async def test_a_day_closes_48_hours_after_its_end_and_stays_as_it_is(maker: Sessions) -> None:
    old, open_ = TODAY - timedelta(days=3), TODAY - timedelta(days=2)
    await _seen_on(maker, old)
    await _seen_on(maker, open_)
    ctx = shop_context(NOW)
    assert await roll_up_days(maker, ctx, NOW) == 4  # also the days without events
    closed = {d.day: d.closed_at is not None for d in await rows(maker, AnalyticsDay)}
    assert closed == {
        old: True,
        open_: False,
        TODAY - timedelta(days=1): False,
        TODAY: False,
    }
    # The raw events of a closed day may go: computing it again would lose its totals.
    async with maker() as session, session.begin():
        await session.execute(AnalyticsEvent.__table__.delete())
        assert await roll_up_day(session, ctx.config, old, NOW) is False
        assert await open_days(session, TODAY) == [open_, TODAY - timedelta(days=1), TODAY]
    assert len(await _totals(maker, "products", AnalyticsRollup.day == old)) == 1


async def test_after_a_long_pause_seven_days_a_run_oldest_first(maker: Sessions) -> None:
    await _seen_on(maker, TODAY - timedelta(days=9))
    ctx = shop_context(NOW)
    assert await roll_up_days(maker, ctx, NOW) == 7
    assert max(d.day for d in await rows(maker, AnalyticsDay)) == TODAY - timedelta(days=3)
    assert await roll_up_days(maker, ctx, NOW) == 3
    assert await roll_up_days(maker, ctx, NOW) == 3  # those three stay open


# --- offer history ------------------------------------------------------------------


def _values(price: str = "50.00", state: str = "new") -> ShelfValues:
    return ShelfValues.model_validate({"price": price, "state": state})


async def _history(maker: Sessions, item: UUID) -> list[tuple[str, datetime, datetime | None]]:
    found = await rows(maker, AnalyticsHistory, AnalyticsHistory.item_id == item)
    found.sort(key=lambda r: r.valid_from)
    return [(r.values["price"], r.valid_from, r.valid_to) for r in found]


async def test_the_history_writes_only_changes(maker: Sessions) -> None:
    item, other = uuid4(), uuid4()
    shelf = Shelf({item: _values(), other: _values()})
    ctx = shop_context(NOW, history=(shelf,))
    times = [NOW + timedelta(hours=h) for h in range(6)]
    assert await compare_offers(maker, ctx, times[0]) == 2
    assert await compare_offers(maker, ctx, times[1]) == 0
    shelf.items[item] = _values("60.00")
    assert await compare_offers(maker, ctx, times[2]) == 1
    del shelf.items[item]
    assert await compare_offers(maker, ctx, times[3]) == 1
    assert await compare_offers(maker, ctx, times[4]) == 0
    shelf.items[item] = _values("60.00")
    assert await compare_offers(maker, ctx, times[5]) == 1
    assert await _history(maker, item) == [
        ("50.00", times[0], times[2]),
        ("60.00", times[2], times[3]),
        ("60.00", times[5], None),
    ]
    assert await _history(maker, other) == [("50.00", times[0], None)]


async def test_a_long_list_is_compared_in_parts(maker: Sessions) -> None:
    ids: Sequence[UUID] = sorted(uuid4() for _ in range(5))
    shelf = Shelf({i: _values() for i in ids})
    ctx = shop_context(NOW, history=(shelf,))

    async def run() -> int:
        return await compare_offers(maker, ctx, NOW, limit=2)

    assert [await run() for _ in range(3)] == [2, 2, 1]
    assert await rows(maker, AnalyticsCursor) == []  # the end was reached
    del shelf.items[ids[1]], shelf.items[ids[4]]
    # The first part is 0 and 2, so 1 is gone. What comes later was not looked at.
    assert await run() == 1
    assert (await _history(maker, ids[1]))[0][2] == NOW
    assert (await _history(maker, ids[4]))[0][2] is None
    assert await run() == 1  # 3, and then the end: 4 is gone
    assert (await _history(maker, ids[4]))[0][2] == NOW
    assert await run() == 0


async def test_two_comparisons_at_once_write_a_change_once(sessions: Sessions) -> None:
    item = uuid4()
    ctx = shop_context(NOW, history=(Shelf({item: _values()}),))
    assert sorted(
        await asyncio.gather(*(compare_offers(sessions, ctx, NOW) for _ in range(3)))
    ) == [0, 0, 1]


# --- cleaning up --------------------------------------------------------------------


async def test_old_raw_events_go_and_their_totals_stay(maker: Sessions) -> None:
    old, recent = TODAY - timedelta(days=91), TODAY - timedelta(days=90)
    await _seen_on(maker, old, 5)
    await _seen_on(maker, recent)
    ctx = shop_context(NOW)
    while await roll_up_days(maker, ctx, NOW) == 7:
        pass
    await clean_up(maker, ctx, NOW, batch=2)
    assert {e.day for e in await rows(maker, AnalyticsEvent)} == {recent}
    purged = await rows(maker, AnalyticsDay, AnalyticsDay.purged_at.is_not(None))
    assert [d.day for d in purged] == [old]
    totals = await _totals(maker, "products", AnalyticsRollup.day == old)
    assert list(totals.values()) == [(5, 1, None)]


async def test_an_open_day_is_never_purged(maker: Sessions) -> None:
    await _seen_on(maker, TODAY - timedelta(days=100), 3)
    # Not totalled yet, so not closed: neither age nor the row limit may take it.
    await clean_up(maker, shop_context(NOW, max_rows=1), NOW)
    assert len(await rows(maker, AnalyticsEvent)) == 3


async def test_over_the_row_limit_the_oldest_closed_days_go_first(maker: Sessions) -> None:
    for days in (5, 4, 0):
        await _seen_on(maker, TODAY - timedelta(days=days), 4)
    ctx = shop_context(NOW, max_rows=6)
    await roll_up_days(maker, ctx, NOW)
    await clean_up(maker, ctx, NOW, batch=4)
    left = [e.day for e in await rows(maker, AnalyticsEvent)]
    assert (left.count(TODAY - timedelta(days=4)), left.count(TODAY), len(left)) == (2, 4, 6)
    # A smaller limit can only take what is closed.
    ctx.max_rows = 1
    await clean_up(maker, ctx, NOW)
    assert [e.day for e in await rows(maker, AnalyticsEvent)] == [TODAY] * 4


async def test_detailed_totals_and_history_go_after_months(maker: Sessions) -> None:
    ctx = shop_context(NOW)
    cutoff = months_before(TODAY, 25)
    assert cutoff == date(2024, 11, 22)
    async with maker() as session, session.begin():
        for day in (cutoff - timedelta(days=1), cutoff):
            session.add(AnalyticsDrop(day=day, source="web", reason="late", events=1))
            for name in ("shops", "prices"):
                session.add(
                    AnalyticsRollup(
                        day=day,
                        rollup=name,
                        event="product_seen",
                        key=b"k",
                        dims={},
                        events=1,
                        visits=1,
                    )
                )
            for valid_to in (datetime(day.year, day.month, day.day, tzinfo=UTC), None):
                session.add(
                    AnalyticsHistory(
                        id=uuid4(),
                        kind="product",
                        subject_id=LAMP,
                        item_id=uuid4(),
                        owner_id=SHOP,
                        values={},
                        valid_from=datetime(2024, 1, 1, tzinfo=UTC),
                        valid_to=valid_to,
                    )
                )
    assert await clean_up(maker, ctx, NOW) == 3
    assert [d.day for d in await rows(maker, AnalyticsDrop)] == [cutoff]
    kept = {(r.rollup, r.day) for r in await rows(maker, AnalyticsRollup)}
    assert kept == {
        ("shops", cutoff - timedelta(days=1)),  # without a limit
        ("shops", cutoff),
        ("prices", cutoff),
    }
    assert len(await rows(maker, AnalyticsHistory)) == 3


def test_months_before_the_end_of_a_month() -> None:
    assert months_before(date(2026, 3, 31), 1) == date(2026, 2, 28)
    assert months_before(date(2026, 1, 15), 25) == date(2023, 12, 15)


async def test_secrets_go_once_no_event_can_need_them(maker: Sessions) -> None:
    ctx = shop_context(NOW)
    await _seen_on(maker, TODAY)
    midnight = datetime(2026, 12, 23, tzinfo=UTC)

    async def salts() -> int:
        async with maker() as session:
            return (
                await session.execute(select(func.count()).select_from(AnalyticsSalt))
            ).scalar_one()

    await clean_up(maker, ctx, midnight + timedelta(minutes=59))
    assert await salts() == 1  # an event from yesterday may still arrive
    await clean_up(maker, ctx, midnight + timedelta(minutes=61))
    assert await salts() == 0


# --- the kit --------------------------------------------------------------------------


# --- the health report ----------------------------------------------------------------


async def test_the_health_report(maker: Sessions) -> None:
    yesterday = shop_context(NOW - timedelta(days=1))
    await send(maker, yesterday, seen(), seen(name="made_up"), seen(name="order_sent"))
    ctx = shop_context(NOW)
    order_sent = seen(None, name="order_sent", props={})
    await send(maker, ctx, seen(), seen(), order_sent, order_sent)
    await send(maker, ctx, seen(), address="203.0.113.8")
    await send(maker, ctx, seen(name="made_up"), seen(age_ms=3_600_001))
    await send(maker, ctx, seen(), agent="Googlebot/2.1")
    await order(maker, ctx, "50.00")
    await order(maker, ctx, "60.00")
    await order(maker, shop_context(NOW - timedelta(days=9)), "9.00", NOW - timedelta(days=9))
    await roll_up_days(maker, ctx, NOW)

    async with maker() as session:
        report = await health(session, ctx, 3)
    assert report.collecting is True
    assert (report.first_day, report.last_day) == (TODAY - timedelta(days=2), TODAY)
    assert [(e.name, e.source, e.events, e.visits) for e in report.events] == [
        ("product_seen", "web", 4, 3),
        ("order_sent", "web", 1, 1),
        ("order_placed", "server", 2, 0),
        ("looked_for", "web", 0, 0),
        ("basket_filled", "web", 0, 0),
        ("basket_refused", "web", 0, 0),
    ]
    assert [(d.web, d.server, d.dropped) for d in report.days] == [(0, 0, 0), (1, 0, 2), (4, 2, 3)]
    assert {(d.source, d.reason): d.events for d in report.drops} == {
        ("web", "unknown"): 2,
        ("web", "invalid"): 1,
        ("web", "late"): 1,
        ("web", "bot"): 1,
    }
    assert report.drops[0].reason == "unknown"  # the most first
    [check] = report.cross_checks
    assert (check.web_event, check.server_event, check.web, check.server) == (
        "order_sent",
        "order_placed",
        1,
        2,
    )
    assert (report.web_events_with_country, report.stored_events) == (5, 8)
    assert (report.max_stored_events, report.totals_updated_at) == (600_000, NOW)
    assert report.storage_bytes > 0


async def test_the_health_report_of_an_empty_service(maker: Sessions) -> None:
    async with maker() as session:
        report = await health(session, shop_context(NOW, enabled=False), 1)
    assert (report.collecting, report.totals_updated_at, report.drops) == (False, None, [])
    assert [(d.day, d.web, d.server, d.dropped) for d in report.days] == [(TODAY, 0, 0, 0)]


async def test_two_calls_at_once_count_every_drop(sessions: Sessions) -> None:
    ctx = shop_context(NOW)
    calls = [send(sessions, ctx, seen(name="made_up"), seen(age_ms=3_600_001)) for _ in range(5)]
    await asyncio.gather(*calls)
    assert {d.reason: d.events for d in await rows(sessions, AnalyticsDrop)} == {
        "unknown": 5,
        "late": 5,
    }


def test_the_storage_counts_every_table() -> None:
    ours = {name for name in Base.metadata.tables if name.startswith("analytics_")}
    assert {model.__tablename__ for model in TABLES} == ours


async def test_the_schema_file_makes_the_same_tables(db_session: AsyncSession) -> None:
    """docs/analytics/schema.sql, for projects without our migrations."""
    columns = text("""
        SELECT table_name, column_name, data_type, character_maximum_length, numeric_precision,
               is_nullable, column_default
        FROM information_schema.columns
        WHERE table_schema = :schema AND table_name LIKE 'analytics%' ORDER BY 1, 2
    """)
    indexes = text("""
        SELECT indexname, replace(indexdef, :schema || '.', '') FROM pg_indexes
        WHERE schemaname = :schema AND tablename LIKE 'analytics%' ORDER BY 1
    """)

    async def described(schema: str) -> list[list[tuple[Any, ...]]]:
        found = [await db_session.execute(q, {"schema": schema}) for q in (columns, indexes)]
        return [[tuple(row) for row in result] for result in found]

    ours = await described("public")
    await db_session.execute(text("CREATE SCHEMA kit"))
    await db_session.execute(text("SET LOCAL search_path TO kit"))
    sql = re.sub(r"--.*", "", SCHEMA.read_text(encoding="utf-8"))
    for statement in filter(None, (part.strip() for part in sql.split(";"))):
        await db_session.execute(text(statement))
    assert len(ours[0]) == 43
    assert await described("kit") == ours
