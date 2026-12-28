"""Analytics in the marketplace: what the website may report, booking events, and offers."""

from collections import Counter
from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.events import EVENT_TYPES, BookingCreatedData, Envelope, parse_data
from app.core.clock import utc_now
from app.core.outbox import OutboxEvent, OutboxStatus
from app.gateway import RateLimiter
from app.integrations.analytics import BOOKING_EVENTS
from app.modules.analytics.history import compare_offers
from app.modules.analytics.ingest import Ingest
from app.modules.analytics.models import (
    AnalyticsDrop,
    AnalyticsEvent,
    AnalyticsHistory,
    AnalyticsRollup,
)
from app.modules.bookings.events import publish_booking_change
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.cancellation.models import CancellationPolicy, CancellationPolicyRule
from app.modules.catalog.models import Category, Destination
from app.modules.tours.models import Tour, TourDate, TourDateStatus, TourStatus
from app.modules.users.models import ApprovalStatus, User, UserRole
from tests.conftest import Drain
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.helpers import auth_headers

URL = "/api/v1/analytics/events"
AGENT = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) Mobile/15E Safari/604"
MONA = "mona@example.com"
TABLES = ("events", "rollups", "history", "days", "salts", "cursors", "drops")


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session, email="owner@nile.example.com")


@pytest.fixture
async def traveler(db_session: AsyncSession) -> User:
    return await make_user(db_session, email=MONA)


@pytest.fixture
async def tour(db_session: AsyncSession, provider: User) -> Tour:
    return await make_tour(db_session, provider, status=TourStatus.published)


@pytest.fixture
async def date(db_session: AsyncSession, tour: Tour) -> TourDate:
    return await make_tour_date(db_session, tour)


def event(name: str, tour: Tour | None = None, **props: Any) -> dict[str, Any]:
    subject = {"subject_id": str(tour.id)} if tour else {}
    return {"id": str(uuid4()), "name": name, "props": props, "age_ms": 0} | subject


async def post(client: AsyncClient, *events: Any, **headers: str) -> int:
    r = await client.post(URL, json={"events": events}, headers={"User-Agent": AGENT} | headers)
    return r.status_code


async def stored(session: AsyncSession, source: str = "web") -> list[AnalyticsEvent]:
    stmt = select(AnalyticsEvent).where(AnalyticsEvent.source == source)
    return list(await session.scalars(stmt.order_by(AnalyticsEvent.occurred_at)))


# --- the website's events --------------------------------------------------------------


async def test_a_quote_carries_the_servers_facts(
    client: AsyncClient, db_session: AsyncSession, tour: Tour, date: TourDate
) -> None:
    date.reserved_capacity = 3
    await db_session.flush()
    quote = event("quote_seen", tour, item_id=str(date.id), group=2, price="50.00")
    assert await post(client, quote) == 204
    [row] = await stored(db_session)
    assert (row.owner_id, row.subject_id, row.device) == (tour.provider_id, tour.id, "phone")
    assert row.props == {
        "item_id": str(date.id),
        "group": 2,
        "price": "50.00",
        "price_current": True,
        "currency": "USD",
        "places_left": 7,
        # The date starts at 00:00 UTC in 7 days, so 6 whole days are left.
        "days_ahead": 6,
    }


async def test_a_quote_at_the_dates_price_is_current(
    client: AsyncClient, db_session: AsyncSession, tour: Tour, date: TourDate
) -> None:
    """With a date it is the date's price. With only the tour it is the "from" price."""
    date.price_per_person, tour.from_price = Decimal("80.00"), Decimal("45.00")
    await db_session.flush()
    choice = {"item_id": str(date.id), "group": 2}
    await post(
        client,
        event("quote_seen", tour, price="80.00", **choice),
        event("quote_seen", tour, price="50.00", **choice),
        event("tour_viewed", tour, price="45.00"),
        event("tour_viewed", tour, price="50.00"),
    )
    rows = await stored(db_session)
    assert [(r.props["price"], r.props["price_current"]) for r in rows] == [
        ("80.00", True),
        ("50.00", False),
        ("45.00", True),
        ("50.00", False),
    ]


async def test_every_website_event_is_accepted(
    client: AsyncClient, db_session: AsyncSession, tour: Tour, date: TourDate
) -> None:
    chosen = {"item_id": str(date.id), "group": 2}
    events = [
        event("page_opened", page="home"),
        event("tours_searched", destination="luxor", sort="newest", has_words=True, results="0"),
        event("tours_searched", has_words=True, by_sentence=True, results="1-5"),
        event("tour_viewed", tour, price="50.00"),
        event("sign_in_asked", tour),
        event("booking_form_opened", tour, price="50.00"),
        event("quote_seen", tour, price="50.00", **chosen),
        event("booking_sent", tour, price="50.00", **chosen),
        event("booking_refused", tour, reason="sold_out", **chosen),
    ]
    assert await post(client, *events) == 204
    assert len(await stored(db_session)) == len(events)


async def test_a_place_that_does_not_exist_is_counted_as_other(
    client: AsyncClient, db_session: AsyncSession, tour: Tour
) -> None:
    destination = await db_session.scalar(
        select(Destination.slug).where(Destination.id == tour.destination_id)
    )
    category = await db_session.scalar(select(Category.slug).where(Category.id == tour.category_id))
    assert (
        await post(
            client,
            event("tours_searched", destination=destination, category=category, results="1-5"),
            *(event("tours_searched", destination=f"made-up-{i}", results="0") for i in range(5)),
            event("tours_searched", category="made-up", results="0"),
            event("tours_searched", results="0"),
        )
        == 204
    )
    found = [
        (r.props.get("destination"), r.props.get("category")) for r in await stored(db_session)
    ]
    assert Counter(found) == {
        (destination, category): 1,
        ("other", None): 5,
        (None, "other"): 1,
        (None, None): 1,
    }


@pytest.mark.parametrize("hidden", ["draft", "suspended", "other_tour", "words"])
async def test_what_is_not_public_or_not_allowed_is_dropped(
    client: AsyncClient,
    db_session: AsyncSession,
    provider: User,
    tour: Tour,
    date: TourDate,
    hidden: str,
) -> None:
    sent = event("quote_seen", tour, item_id=str(date.id), group=2, price="50.00")
    if hidden == "draft":
        tour.status = TourStatus.unpublished
    elif hidden == "suspended":
        assert provider.provider_profile is not None
        provider.provider_profile.approval_status = ApprovalStatus.suspended
    elif hidden == "other_tour":
        other = await make_tour(db_session, provider, status=TourStatus.published)
        sent["subject_id"] = str(other.id)  # the date is not one of its dates
    else:
        sent["props"]["words"] = "hotel near the nile"
    await db_session.flush()
    assert await post(client, sent) == 204
    assert await stored(db_session) == []


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"events": []},
        {"events": [{"id": "x", "name": "page_opened", "age_ms": 0}]},
        {"events": [{"id": str(uuid4()), "name": "page_opened", "age_ms": -1}]},
        {"events": [{"id": str(uuid4()), "name": "page_opened", "age_ms": 0}] * 21},
        {"events": [{"id": str(uuid4()), "name": "page_opened", "age_ms": 0}], "email": MONA},
    ],
)
async def test_a_malformed_call_is_refused(client: AsyncClient, body: Any) -> None:
    assert (await client.post(URL, json=body)).status_code == 422


async def test_a_large_call_is_refused(client: AsyncClient) -> None:
    assert await post(client, event("page_opened", page="home", more="x" * 17_000)) == 413


async def test_the_limit_is_60_calls_a_minute_per_address(
    app: FastAPI, client: AsyncClient
) -> None:
    app.state.rate_limiter = RateLimiter(enabled=True)
    answers = [await post(client, event("page_opened", page="home")) for _ in range(61)]
    assert answers == [204] * 60 + [429]


async def test_the_country_counts_only_from_the_edge(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await post(client, event("page_opened", page="home"), **{"X-Edge-Country": "EG"})
    [row] = await stored(db_session)
    assert row.country is None


# --- booking events --------------------------------------------------------------------


async def _book(client: AsyncClient, traveler: User, tour: Tour, date: TourDate) -> str:
    r = await client.post(
        "/api/v1/bookings",
        headers=auth_headers(traveler),
        json={
            "tour_id": str(tour.id),
            "tour_date_id": str(date.id),
            "number_of_travelers": 3,
            "contact_name": "Mona Adel",
            "contact_email": MONA,
        },
    )
    assert r.status_code == 201, r.text
    booking_id: str = r.json()["id"]
    return booking_id


async def test_a_booking_is_counted_and_its_email_still_goes(
    client: AsyncClient,
    db_session: AsyncSession,
    outbox: Any,
    drain: Drain,
    traveler: User,
    tour: Tour,
    date: TourDate,
) -> None:
    await _book(client, traveler, tour, date)
    await drain()
    assert len(outbox) == 1
    [row] = await stored(db_session, "server")
    assert (row.name, row.subject_id, row.owner_id) == (
        "booking_requested",
        tour.id,
        tour.provider_id,
    )
    assert row.props == {
        "group": 3,
        "price": "50.00",
        "value": "150.00",
        "currency": "USD",
        "days_ahead": 6,
        "places_left": 10,  # before these three
    }
    assert (row.visit, row.country, row.device, row.channel) == (None, None, None, None)


@pytest.mark.parametrize("broken", ["insert", "database", "mapping"])
async def test_the_booking_email_goes_out_when_analytics_is_broken(
    app: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
    outbox: Any,
    drain: Drain,
    monkeypatch: pytest.MonkeyPatch,
    traveler: User,
    tour: Tour,
    date: TourDate,
    broken: str,
) -> None:
    async def fail(*_: Any) -> Any:
        raise RuntimeError(f"no {MONA}")

    if broken == "insert":
        monkeypatch.setattr(Ingest, "_insert", fail)
    elif broken == "mapping":
        monkeypatch.setattr("app.integrations.analytics.days_ahead", None)  # cannot be called
    else:  # an error of PostgreSQL itself, which would spoil the whole transaction
        await db_session.execute(text("ALTER TABLE analytics_events RENAME TO gone"))
    await _book(client, traveler, tour, date)
    await drain()
    [(to, _, _)] = outbox
    assert to == "owner@nile.example.com"
    [row] = list(await db_session.scalars(select(OutboxEvent)))
    assert (row.status, row.attempts) == (OutboxStatus.processed, 0)
    if broken != "database":
        assert await stored(db_session, "server") == []
    [drop] = list(await db_session.scalars(select(AnalyticsDrop)))
    assert (drop.source, drop.reason, drop.events) == ("server", "failed", 1)
    failed = 'analytics_events_total{outcome="failed",source="server"} 1.0'
    assert failed in (await client.get("/metrics")).text


async def test_every_booking_event_gives_one_row(
    db_session: AsyncSession, drain: Drain, traveler: User, tour: Tour, date: TourDate
) -> None:
    for status in BookingStatus:
        booking = await make_booking(db_session, traveler, tour, date, status=status, travelers=1)
        await publish_booking_change(db_session, booking, status, actor_id=traveler.id)
    await db_session.commit()
    await drain()
    names = [row.name for row in await stored(db_session, "server")]
    assert sorted(names) == sorted(BOOKING_EVENTS.values())
    assert len(names) == len(BookingStatus)


def test_the_counted_events_exist() -> None:
    assert set(BOOKING_EVENTS) <= set(EVENT_TYPES)


async def test_a_queued_event_from_before_still_parses(
    db_session: AsyncSession, traveler: User, tour: Tour, date: TourDate
) -> None:
    booking = await make_booking(db_session, traveler, tour, date)
    await publish_booking_change(
        db_session, booking, BookingStatus.pending, actor_id=traveler.id, seats_before=4
    )
    [row] = list(await db_session.scalars(select(OutboxEvent)))
    payload = row.payload
    assert payload["data"].pop("seats_before") == 4
    data = parse_data(Envelope.model_validate(payload))
    assert isinstance(data, BookingCreatedData) and data.seats_before is None


# --- privacy ---------------------------------------------------------------------------


async def test_nothing_personal_is_stored(
    app: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
    drain: Drain,
    monkeypatch: pytest.MonkeyPatch,
    traveler: User,
    tour: Tour,
    date: TourDate,
) -> None:
    """A signed-in traveler looks, books, and the scheduled jobs run. Then every column of every
    analytics table is searched."""
    token = auth_headers(traveler)
    choice = {"item_id": str(date.id), "group": 3, "price": "50.00"}
    sent = [event("tour_viewed", tour, price="50.00"), event("booking_sent", tour, **choice)]
    body = {"events": sent, "referrer": "mail.private.example"}
    r = await client.post(URL, json=body, headers={"User-Agent": AGENT} | token)
    assert r.status_code == 204
    booking_id = await _book(client, traveler, tour, date)
    await drain()
    monkeypatch.setattr(app.state.settings, "jobs_token", SecretStr("t" * 40))
    r = await client.post("/internal/tick", headers={"Authorization": f"Bearer {'t' * 40}"})
    jobs = r.json()["jobs"]
    assert (jobs["analytics_rollup"], jobs["analytics_history"]) == (1, 1)

    found = []
    for table in TABLES:
        stmt = text(f"SELECT to_jsonb(t)::text FROM analytics_{table} t")
        found += list(await db_session.scalars(stmt))
    everything = "\n".join(found)
    assert str(tour.id) in everything  # the search does find things
    [envelope] = list(await db_session.scalars(select(OutboxEvent.id)))
    booking = await db_session.get(Booking, booking_id)
    assert booking is not None
    for secret in (
        "127.0.0.1",
        "iPhone",
        "Mozilla",
        "private.example",
        str(traveler.id),
        traveler.email,
        traveler.name,
        "Mona",
        booking_id,
        str(envelope),
    ):
        assert secret not in everything, secret


async def test_signing_in_changes_nothing_that_is_stored(
    client: AsyncClient, db_session: AsyncSession, traveler: User
) -> None:
    await post(client, event("page_opened", page="home"))
    await post(client, event("page_opened", page="home"), **auth_headers(traveler))
    first, second = await stored(db_session)
    ours = ("visit", "owner_id", "subject_id", "country", "device", "channel", "props")
    assert [getattr(first, c) for c in ours] == [getattr(second, c) for c in ours]


# --- offers and totals ------------------------------------------------------------------


async def test_the_history_of_a_date(
    app: FastAPI, db_session: AsyncSession, tour: Tour, date: TourDate
) -> None:
    sessions, ctx = app.state.worker.sessions, app.state.analytics
    now = utc_now()
    steps: list[tuple[Any, str, Any]] = [
        (date, "reserved_capacity", 2),
        (date, "capacity", 12),
        (tour, "price_per_person", Decimal("65.00")),
        (date, "status", TourDateStatus.closed),
        (date, "status", TourDateStatus.open),
        (tour, "status", TourStatus.unpublished),
    ]
    assert await compare_offers(sessions, ctx, now) == 1
    for hours, (row, name, value) in enumerate(steps, start=1):
        setattr(row, name, value)
        await db_session.commit()
        assert await compare_offers(sessions, ctx, now + timedelta(hours=hours)) == 1, name
        assert await compare_offers(sessions, ctx, now + timedelta(hours=hours)) == 0, name
    H = AnalyticsHistory
    rows = list(await db_session.scalars(select(H).order_by(H.valid_from)))
    seen = [(r.values["price"], r.values["capacity"], r.values["reserved"]) for r in rows]
    assert seen == [
        ("50.00", 10, 0),
        ("50.00", 10, 2),
        ("50.00", 12, 2),
        ("65.00", 12, 2),
        ("65.00", 12, 2),  # open again
    ]
    hours_long = [(r.valid_to - r.valid_from) / timedelta(hours=1) for r in rows]
    assert hours_long == [1, 1, 1, 1, 1]
    assert {(r.item_id, r.subject_id, r.owner_id) for r in rows} == {
        (date.id, tour.id, tour.provider_id)
    }


async def test_offer_history_has_the_dates_price(
    app: FastAPI, db_session: AsyncSession, tour: Tour, date: TourDate
) -> None:
    date.price_per_person = Decimal("80.00")
    await db_session.flush()
    assert await compare_offers(app.state.worker.sessions, app.state.analytics, utc_now()) == 1
    (row,) = await db_session.scalars(select(AnalyticsHistory))
    assert row.values["price"] == "80.00"


async def test_the_history_has_the_policy(
    app: FastAPI, db_session: AsyncSession, tour: Tour, date: TourDate
) -> None:
    """The policy, and until how many hours before the start cancelling is free (None: never)."""
    sessions, ctx, now = app.state.worker.sessions, app.state.analytics, utc_now()
    strict = await db_session.scalar(
        select(CancellationPolicy).where(CancellationPolicy.name == "Strict")
    )
    assert strict is not None
    never = CancellationPolicy(
        name="Never",
        description="x",
        rules=[CancellationPolicyRule(min_hours_before=0, penalty_percent=100)],
    )
    db_session.add(never)
    await db_session.flush()
    first = tour.cancellation_policy_id
    assert await compare_offers(sessions, ctx, now) == 1
    for hours, policy in enumerate((strict, never), start=1):
        tour.cancellation_policy_id = policy.id
        await db_session.commit()
        assert await compare_offers(sessions, ctx, now + timedelta(hours=hours)) == 1
    H = AnalyticsHistory
    rows = await db_session.scalars(select(H).order_by(H.valid_from))
    assert [(r.values["policy_id"], r.values["free_hours"]) for r in rows] == [
        (str(first), 24),
        (str(strict.id), 336),
        (str(never.id), None),
    ]


async def test_a_cancellation_says_who_and_what_it_costs(
    client: AsyncClient,
    db_session: AsyncSession,
    drain: Drain,
    traveler: User,
    tour: Tour,
) -> None:
    tomorrow = await make_tour_date(db_session, tour, days_from_now=1)
    booking = await make_booking(
        db_session, traveler, tour, tomorrow, status=BookingStatus.accepted, travelers=2
    )
    r = await client.post(
        f"/api/v1/bookings/{booking.id}/cancel",
        headers=auth_headers(traveler),
        json={"confirmed_penalty": "100.00"},
    )
    assert r.status_code == 200, r.text
    await drain()
    [row] = await stored(db_session, "server")
    assert row.name == "booking_cancelled"
    assert (row.props["cancelled_by"], row.props["penalty_percent"]) == ("traveler", 100)


async def test_only_dates_on_offer_are_in_the_history(
    app: FastAPI, db_session: AsyncSession, provider: User, tour: Tour, date: TourDate
) -> None:
    await make_tour_date(db_session, tour, days_from_now=-1)
    await make_tour_date(db_session, tour, days_from_now=9, status=TourDateStatus.closed)
    draft = await make_tour(db_session, provider)
    await make_tour_date(db_session, draft)
    pending = await make_provider(db_session, approval_status=ApprovalStatus.suspended)
    hidden = await make_tour(db_session, pending, status=TourStatus.published)
    await make_tour_date(db_session, hidden)
    await db_session.commit()
    await compare_offers(app.state.worker.sessions, app.state.analytics, utc_now())
    assert list(await db_session.scalars(select(AnalyticsHistory.item_id))) == [date.id]


async def test_the_pricing_totals(
    app: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
    drain: Drain,
    monkeypatch: pytest.MonkeyPatch,
    traveler: User,
    tour: Tour,
    date: TourDate,
) -> None:
    choice = {"item_id": str(date.id), "group": 3}
    await post(
        client,
        event("quote_seen", tour, price="50.00", **choice),
        event("quote_seen", tour, price="40.00", **choice),  # an old page
    )
    await _book(client, traveler, tour, date)
    await drain()
    monkeypatch.setattr(app.state.settings, "jobs_token", SecretStr("t" * 40))
    await client.post("/internal/tick", headers={"Authorization": f"Bearer {'t' * 40}"})
    R = AnalyticsRollup
    offers = list(await db_session.scalars(select(R).where(R.rollup == "offers")))
    same = {"price": "50.00", "currency": "USD", "lead": "4-7", "seats": "10+", "group": "3-4"}
    assert {(r.event, r.events, r.visits) for r in offers} == {
        ("quote_seen", 1, 1),
        ("booking_requested", 1, 0),
    }
    assert [r.dims for r in offers] == [same, same]
    [value] = list(await db_session.scalars(select(R).where(R.rollup == "bookings")))
    assert (value.events, value.value, value.dims) == (1, Decimal("150.00"), {"currency": "USD"})


async def test_a_failing_analytics_job_does_not_stop_the_others(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_: Any) -> int:
        raise ConnectionError("asleep")

    monkeypatch.setattr("app.modules.jobs.router.roll_up_days", broken)
    monkeypatch.setattr(app.state.settings, "jobs_token", SecretStr("t" * 40))
    r = await client.post("/internal/tick", headers={"Authorization": f"Bearer {'t' * 40}"})
    jobs = r.json()["jobs"]
    assert list(jobs)[-3:] == ["analytics_rollup", "analytics_history", "analytics_cleanup"]
    assert (jobs["analytics_rollup"], jobs["analytics_history"]) == (-1, 0)


# --- the health report --------------------------------------------------------------------


async def test_the_health_report_for_admins(
    client: AsyncClient,
    db_session: AsyncSession,
    drain: Drain,
    traveler: User,
    tour: Tour,
    date: TourDate,
) -> None:
    admin = await make_user(db_session, email="admin@example.com", role=UserRole.admin)
    choice = {"item_id": str(date.id), "group": 3, "price": "50.00"}
    await post(client, event("tour_viewed", tour, price="50.00"), event("made_up"))
    await post(client, event("booking_sent", tour, **choice))
    await _book(client, traveler, tour, date)
    await _book(client, await make_user(db_session), tour, date)
    await drain()

    url = "/api/v1/admin/analytics/health"
    r = await client.get(url, params={"days": 1}, headers=auth_headers(admin))
    assert r.status_code == 200
    body = r.json()
    counts = {e["name"]: (e["events"], e["visits"]) for e in body["events"]}
    assert (counts["tour_viewed"], counts["quote_seen"]) == ((1, 1), (0, 0))
    assert body["drops"] == [{"source": "web", "reason": "unknown", "events": 1}]
    assert body["cross_checks"] == [
        {
            "web_event": "booking_sent",
            "server_event": "booking_requested",
            "web": 1,
            "server": 2,
        }
    ]
    for days in (0, 91):
        r = await client.get(url, params={"days": days}, headers=auth_headers(admin))
        assert r.status_code == 422


# --- the reports ------------------------------------------------------------------------


async def test_providers_see_their_own_numbers_and_admins_all(
    client: AsyncClient,
    db_session: AsyncSession,
    drain: Drain,
    provider: User,
    traveler: User,
    tour: Tour,
    date: TourDate,
) -> None:
    rival = await make_provider(db_session, email="rival@nile.example.com")
    other = await make_tour(db_session, rival, status=TourStatus.published)
    admin = await make_user(db_session, email="admin@example.com", role=UserRole.admin)
    choice = {"item_id": str(date.id), "group": 3, "price": "50.00"}
    destination = await db_session.scalar(
        select(Destination.slug).where(Destination.id == tour.destination_id)
    )
    await post(
        client,
        event("page_opened", page="tour"),
        event("tours_searched", destination=destination, results="0"),
        event("tour_viewed", tour, price="50.00"),
        event("tour_viewed", other, price="50.00"),
        event("booking_form_opened", tour, price="50.00"),
        event("quote_seen", tour, **choice),
        event("booking_sent", tour, **choice),
    )
    await _book(client, traveler, tour, date)
    await drain()

    async def get(area: str, report: str, user: User, status: int = 200, **params: str) -> Any:
        url = f"/api/v1/{area}/analytics/{report}"
        r = await client.get(url, params=params, headers=auth_headers(user))
        assert r.status_code == status, r.text
        return r.json()

    own = await get("provider", "overview", provider)
    assert {f["name"]: f["value"] for f in own["figures"]} == {
        "visits": 1,
        "views": 1,
        "requests": 1,
        "accepted": 0,
    }
    assert own["value"] == [{"currency": "USD", "amount": "150.00", "previous": None}]
    rivals = await get("provider", "overview", rival)
    assert [f["value"] for f in rivals["figures"]] == [1, 1, 0, 0]
    everything = await get("admin", "overview", admin)
    assert [f["value"] for f in everything["figures"]] == [1, 2, 1, 0]

    mine = await get("provider", "tours", provider, provider_id=str(rival.provider_profile.id))
    assert [(t["subject_id"], t["label"]) for t in mine["items"]] == [(str(tour.id), tour.title)]
    assert (await get("admin", "tours", admin))["total"] == 2

    funnel = await get("provider", "funnel", provider, subject_id=str(tour.id))
    assert [s["visits"] for s in funnel["steps"]] == [1, 0, 1, 1, 1]
    for unknown in (other.id, uuid4()):
        error = await get("provider", "funnel", provider, 404, subject_id=str(unknown))
        assert error["error"]["code"] == "NOT_FOUND"
    assert (await get("admin", "funnel", admin, subject_id=str(other.id)))["steps"][0]["visits"]

    demand = await get("admin", "demand", admin)
    assert demand["lists"][0]["groups"] == [{"value": destination, "searches": 1, "empty": 1}]
    traffic = await get("admin", "traffic", admin)
    assert [d["dimension"] for d in traffic["dimensions"]] == ["channel", "country", "device"]
    assert traffic["dimensions"][2]["groups"] == []  # one visit is too few to name
    for report in ("traffic", "demand", "health"):
        await get("provider", report, provider, 404)


@pytest.mark.parametrize(
    ("params", "field"),
    [
        ({"from": "2026-12-02", "to": "2026-12-01"}, "to"),
        ({"from": "2025-12-01", "to": "2026-12-02"}, "from"),
        ({"from": "0001-01-01", "to": "0001-01-02"}, "from"),
        ({"to": "9999-12-31"}, "to"),
        ({"from": "yesterday"}, "from"),
    ],
)
async def test_a_wrong_period_is_refused(
    client: AsyncClient, provider: User, params: dict[str, str], field: str
) -> None:
    url = "/api/v1/provider/analytics/overview"
    r = await client.get(url, params=params, headers=auth_headers(provider))
    assert (r.status_code, r.json()["error"]["details"][0]["field"]) == (422, field)


async def test_a_whole_year_with_a_leap_day_fits(client: AsyncClient, provider: User) -> None:
    params = {"from": "2024-01-01", "to": "2024-12-31", "by": "month"}
    url = "/api/v1/provider/analytics/overview"
    r = await client.get(url, params=params, headers=auth_headers(provider))
    assert (r.status_code, len(r.json()["series"])) == (200, 12)
