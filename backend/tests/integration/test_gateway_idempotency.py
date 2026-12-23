"""Idempotency-Key with replay (GW§6.8, review focus 3)."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from fastapi import FastAPI, HTTPException
from httpx import AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.gateway import GatewayPorts, SqlIdempotencyStore, idempotent
from app.gateway.idempotency import RecordId, Stored
from app.gateway.identity.api_keys import generate_key
from app.modules.bookings.models import BookingStatus
from app.modules.gateway_admin.models import IdempotencyRecord
from app.modules.reviews.models import Review
from app.modules.tours.models import TourStatus
from app.modules.users.models import User
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.helpers import auth_headers
from tests.unit.gateway.helpers import bare_app, client


@pytest.fixture
async def store(engine: AsyncEngine) -> AsyncIterator[SqlIdempotencyStore]:
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    yield SqlIdempotencyStore(sessions)
    async with sessions() as session:
        await session.execute(delete(IdempotencyRecord))
        await session.commit()


def _app(store: SqlIdempotencyStore) -> tuple[FastAPI, list[str]]:
    ran: list[str] = []
    app = bare_app(
        ports=GatewayPorts(principal_key=lambda r: r.headers.get("x-user"), idempotency=store)
    )

    @app.post("/api/v1/orders", status_code=201, dependencies=[idempotent("orders.create")])
    async def order(body: dict[str, object]) -> dict[str, object]:
        ran.append("order")
        if body.get("slow"):
            await asyncio.sleep(0.3)
        if body.get("fail"):
            raise RuntimeError("broken")
        return {"id": str(uuid.uuid4()), "item": body.get("item")}

    return app, ran


def _h(user: str = "u1", key: str = "k1") -> dict[str, str]:
    return {"x-user": user, "Idempotency-Key": key}


async def test_a_repeat_gets_the_first_answer(store: SqlIdempotencyStore) -> None:
    app, ran = _app(store)
    async with client(app) as c:
        first = await c.post("/api/v1/orders", json={"item": "a"}, headers=_h())
        again = await c.post("/api/v1/orders", json={"item": "a"}, headers=_h())
    assert (again.status_code, again.json()) == (201, first.json())
    assert again.headers["Idempotent-Replayed"] == "true"
    assert "Idempotent-Replayed" not in first.headers
    assert ran == ["order"]


async def test_key_order_and_spacing_do_not_matter(store: SqlIdempotencyStore) -> None:
    app, ran = _app(store)
    async with client(app) as c:
        await c.post(
            "/api/v1/orders",
            content=b'{"item":"a","n":1}',
            headers=_h() | {"Content-Type": "application/json"},
        )
        r = await c.post(
            "/api/v1/orders",
            content=b'{ "n": 1, "item": "a" }',
            headers=_h() | {"Content-Type": "application/json"},
        )
    assert r.headers.get("Idempotent-Replayed") == "true" and ran == ["order"]


async def test_another_body_with_the_same_key_is_refused(store: SqlIdempotencyStore) -> None:
    app, ran = _app(store)
    async with client(app) as c:
        await c.post("/api/v1/orders", json={"item": "a"}, headers=_h())
        r = await c.post("/api/v1/orders", json={"item": "b"}, headers=_h())
    assert (r.status_code, r.json()["error"]["code"]) == (422, "IDEMPOTENCY_KEY_REUSED")
    assert ran == ["order"]


async def test_two_at_once_one_runs_one_waits(store: SqlIdempotencyStore) -> None:
    app, ran = _app(store)
    async with client(app) as c:
        a, b = await asyncio.gather(
            c.post("/api/v1/orders", json={"slow": True}, headers=_h()),
            c.post("/api/v1/orders", json={"slow": True}, headers=_h()),
        )
    codes = sorted([a.status_code, b.status_code])
    assert codes == [201, 409] and ran == ["order"]
    busy = a if a.status_code == 409 else b
    assert busy.json()["error"]["code"] == "IDEMPOTENCY_IN_PROGRESS"
    assert busy.headers["Retry-After"] == "1"


async def test_a_server_error_drops_the_record(store: SqlIdempotencyStore) -> None:
    app, ran = _app(store)
    async with client(app) as c:
        failed = await c.post("/api/v1/orders", json={"fail": True}, headers=_h())
        retried = await c.post("/api/v1/orders", json={"fail": True}, headers=_h())
    assert failed.status_code == retried.status_code == 500
    assert ran == ["order", "order"]


async def test_refusals_are_not_kept(store: SqlIdempotencyStore, engine: AsyncEngine) -> None:
    app, ran = _app(store)

    @app.post("/api/v1/refused/{status}", dependencies=[idempotent("refused")])
    async def refused(status: int, size: int = 10) -> None:
        raise HTTPException(status, "x" * size)

    async def kept() -> int:
        async with async_sessionmaker(engine)() as session:
            return len((await session.scalars(select(IdempotencyRecord.key))).all())

    async with client(app) as c:
        for status in (401, 403, 422, 429):
            await c.post(f"/api/v1/refused/{status}", headers=_h(key=f"r{status}"))
        await c.post("/api/v1/refused/409", params={"size": 5000}, headers=_h(key="big"))
        assert (await c.post("/api/v1/orders", json=[], headers=_h())).status_code == 422
        assert await kept() == 0
        await c.post("/api/v1/refused/409", headers=_h(key="small"))
        assert await kept() == 1
        # The corrected request may use the same key.
        assert (await c.post("/api/v1/orders", json={}, headers=_h())).status_code == 201


async def test_a_caller_keeps_only_the_newest_records(engine: AsyncEngine) -> None:
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    small = SqlIdempotencyStore(sessions, max_records=3)
    app, _ = _app(small)
    async with client(app) as c:
        await c.post("/api/v1/orders", json={}, headers=_h("u2", "other"))
        for i in range(5):
            await c.post("/api/v1/orders", json={}, headers=_h("u1", f"k{i}"))
    async with sessions() as session:
        found = await session.execute(select(IdempotencyRecord.principal, IdempotencyRecord.key))
        rows = {tuple(row) for row in found}
        await session.execute(delete(IdempotencyRecord))
        await session.commit()
    assert rows == {("u2", "other"), ("u1", "k2"), ("u1", "k3"), ("u1", "k4")}


async def test_a_made_up_api_key_writes_nothing(client: AsyncClient, engine: AsyncEngine) -> None:
    for _ in range(3):
        r = await client.post(
            f"/api/v1/bookings/{uuid.uuid4()}/reviews",
            headers={"X-API-Key": generate_key("test").raw, "Idempotency-Key": "k"},
            json={"rating": 5},
        )
        assert r.status_code == 401
    async with async_sessionmaker(engine)() as session:
        assert (await session.scalars(select(IdempotencyRecord.key))).all() == []


async def test_keys_belong_to_one_principal(store: SqlIdempotencyStore) -> None:
    app, ran = _app(store)
    async with client(app) as c:
        mine = await c.post("/api/v1/orders", json={"item": "a"}, headers=_h("u1"))
        theirs = await c.post("/api/v1/orders", json={"item": "a"}, headers=_h("u2"))
        anonymous = await c.post(
            "/api/v1/orders", json={"item": "a"}, headers={"Idempotency-Key": "k1"}
        )
    assert mine.json()["id"] != theirs.json()["id"]
    assert "Idempotent-Replayed" not in anonymous.headers
    assert ran == ["order"] * 3


async def test_expired_and_stuck_records_are_taken_over(store: SqlIdempotencyStore) -> None:
    from app.gateway.clock import utc_now

    record = RecordId("u1", "s", "k")
    now = utc_now()
    assert (
        await store.begin(record, "h", now - timedelta(seconds=1), now + timedelta(hours=1))
    ).outcome == "new"
    # Its run died: locked_until passed.
    assert (
        await store.begin(record, "h", now + timedelta(seconds=30), now + timedelta(hours=1))
    ).outcome == "new"
    assert (
        await store.begin(record, "h", now + timedelta(seconds=30), now + timedelta(hours=1))
    ).outcome == "running"
    await store.finish(record, Stored(201, {"a": 1}, {}))
    found = await store.begin(record, "h", now + timedelta(seconds=30), now + timedelta(hours=1))
    assert (found.outcome, found.stored) == ("replay", Stored(201, {"a": 1}, {}))


async def test_cleanup_removes_expired_records(
    store: SqlIdempotencyStore, engine: AsyncEngine
) -> None:
    from app.gateway.clock import utc_now

    now = utc_now()
    await store.begin(RecordId("u1", "s", "old"), "h", now, now - timedelta(seconds=1))
    await store.begin(RecordId("u1", "s", "new"), "h", now, now + timedelta(hours=1))
    assert await store.cleanup() == 1
    async with async_sessionmaker(engine)() as session:
        keys = (await session.scalars(select(IdempotencyRecord.key))).all()
    assert keys == ["new"]


async def test_a_review_is_written_once_for_a_repeated_click(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The real route: the second click replays the first answer."""
    provider = await make_provider(db_session)
    tour = await make_tour(db_session, provider, status=TourStatus.published)
    date = await make_tour_date(db_session, tour, days_from_now=-3)
    traveler: User = await make_user(db_session)
    booking = await make_booking(db_session, traveler, tour, date, status=BookingStatus.completed)
    url = f"/api/v1/bookings/{booking.id}/reviews"
    h = auth_headers(traveler) | {"Idempotency-Key": f"review-{uuid.uuid4()}"}
    first = await client.post(url, headers=h, json={"rating": 5})
    again = await client.post(url, headers=h, json={"rating": 5})
    assert first.status_code == again.status_code == 201
    assert again.json() == first.json() and again.headers["Idempotent-Replayed"] == "true"
    other = await client.post(url, headers=h, json={"rating": 4})
    assert (other.status_code, other.json()["error"]["code"]) == (422, "IDEMPOTENCY_KEY_REUSED")
    reviews = (
        await db_session.scalars(select(Review).where(Review.booking_id == booking.id))
    ).all()
    assert len(reviews) == 1
