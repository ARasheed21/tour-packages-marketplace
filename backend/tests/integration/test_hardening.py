"""Small promises that cut across modules: logs, limits, error fields, uploads, slugs."""

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import storage as storage_module
from app.core.clock import utc_now
from app.core.rate_limit import RateLimiter
from app.core.storage import LocalStorage
from app.modules.audit.models import AuditEvent
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.reviews.models import Review
from app.modules.tours import service as tours_service
from app.modules.tours.models import Tour, TourStatus
from app.modules.users.models import ApprovalStatus, UserRole, UserStatus
from scripts.seed import seed
from tests.factories import make_provider, make_tour, make_user
from tests.helpers import auth_headers


@pytest.fixture
def limits(app: FastAPI) -> None:
    app.state.rate_limiter = RateLimiter(enabled=True)


# --- access log ------------------------------------------------------------------


async def test_access_log_names_the_user_and_the_route(
    client: AsyncClient, db_session: AsyncSession, capsys: pytest.CaptureFixture[str]
) -> None:
    user = await make_user(db_session)
    blocked = await make_user(db_session, status=UserStatus.suspended)

    async def logged(path: str, **kwargs: Any) -> dict[str, Any]:
        capsys.readouterr()
        await client.get(path, **kwargs)
        lines = [json.loads(x) for x in capsys.readouterr().out.splitlines() if x[:1] == "{"]
        [line] = [x for x in lines if x["event"] == "request"]
        return line

    line = await logged("/api/v1/me/bookings", headers=auth_headers(user))
    assert (line["user_id"], line["route"]) == (str(user.id), "/api/v1/me/bookings")
    line = await logged(f"/api/v1/bookings/{user.id}", headers=auth_headers(blocked))
    assert (line["user_id"], line["status"]) == (str(blocked.id), 403)
    assert line["route"] == "/api/v1/bookings/{booking_id}"
    assert (await logged("/api/v1/tours"))["user_id"] is None
    assert (await logged("/health"))["route"] == "/health"


# --- rate limits -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "limit"),
    [
        ("/auth/register", 5),
        ("/auth/login", 30),
        ("/auth/forgot-password", 3),
        ("/auth/reset-password", 10),
        ("/bookings", 10),
    ],
)
async def test_invalid_bodies_count_too(
    client: AsyncClient, db_session: AsyncSession, limits: None, path: str, limit: int
) -> None:
    h = auth_headers(await make_user(db_session))
    codes = [
        (await client.post(f"/api/v1{path}", headers=h, json={"x": 1})).status_code
        for _ in range(limit + 1)
    ]
    assert codes == [422] * limit + [429]


# --- validation error fields -----------------------------------------------------


async def test_error_fields_do_not_mention_the_variant(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    async def fields(method: str, path: str, body: Any, **kwargs: Any) -> list[str]:
        r = await client.request(method, f"/api/v1{path}", json=body, **kwargs)
        assert r.status_code == 422, r.text
        return [d["field"] for d in r.json()["error"]["details"]]

    admin = await make_user(db_session, role=UserRole.admin)
    url = f"/admin/bookings/{admin.id}"
    assert await fields("PATCH", url, {"status": "cancelled"}, headers=auth_headers(admin)) == [
        "reason"
    ]
    provider = {"account_type": "provider", "name": "A", "email": "nope", "password": "Passw0rd!"}
    assert await fields("POST", "/auth/register", provider) == ["email", "business_name"]
    # A field that happens to be called like its own value keeps its name.
    assert await fields("POST", "/auth/login", {"email": "email", "password": "x"}) == ["email"]


# --- uploads ---------------------------------------------------------------------


async def test_a_failed_write_leaves_nothing_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = LocalStorage(str(tmp_path), "http://test")
    await store.save("tours/a.webp", b"old")

    def disk_full(*_: Any) -> None:
        raise OSError("No space left on device")

    monkeypatch.setattr(storage_module.os, "replace", disk_full)
    for key in ("tours/a.webp", "tours/b.webp"):
        with pytest.raises(OSError, match="No space"):
            await store.save(key, b"new")
    files = {p.name: p.read_bytes() for p in (tmp_path / "tours").iterdir()}  # noqa: ASYNC240
    assert files == {"a.webp": b"old"}


async def test_a_failed_save_adds_no_image(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    media_root: Path,
) -> None:
    provider = await make_provider(db_session)
    tour = await make_tour(db_session, provider, with_image=False)

    async def broken(*_: Any, **__: Any) -> None:
        raise OSError("No space left on device")

    monkeypatch.setattr(LocalStorage, "save", broken)
    created = await client.post(
        "/api/v1/media/uploads",
        headers=auth_headers(provider),
        json={
            "purpose": "tour_photo",
            "filename": "a.jpg",
            "content_type": "image/jpeg",
            "size_bytes": 10,
        },
    )
    assert created.status_code == 201
    r = await client.put(
        created.json()["upload"]["url"], headers=auth_headers(provider), content=b"0123456789"
    )
    assert (r.status_code, r.json()["error"]["code"]) == (500, "INTERNAL_ERROR")
    r = await client.post(
        f"/api/v1/provider/tours/{tour.id}/images",
        headers=auth_headers(provider),
        json={"media_id": created.json()["media_id"]},
    )
    assert (r.status_code, r.json()["error"]["code"]) == (409, "MEDIA_NOT_READY")
    r = await client.get(f"/api/v1/provider/tours/{tour.id}", headers=auth_headers(provider))
    assert r.json()["images"] == []


# --- slugs -----------------------------------------------------------------------


async def test_a_slug_collision_picks_another_suffix(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = await make_provider(db_session)
    h = auth_headers(provider)
    suffixes = iter(["aaaaaa", "aaaaaa", "bbbbbb", "aaaaaa", "bbbbbb", "cccccc"])
    monkeypatch.setattr(tours_service.secrets, "token_hex", lambda _: next(suffixes))
    url = "/api/v1/provider/tours"
    first = await client.post(url, headers=h, json={"title": "Nile"})
    second = await client.post(url, headers=h, json={"title": "Nile"})
    assert [r.json()["slug"] for r in (first, second)] == ["nile-aaaaaa", "nile-bbbbbb"]
    third = await make_tour(db_session, provider, title="Desert")
    r = await client.patch(f"{url}/{third.id}", headers=h, json={"title": "Nile"})
    assert (r.status_code, r.json()["slug"]) == (200, "nile-cccccc")


# --- moderation ------------------------------------------------------------------


async def test_approving_an_outdated_version(client: AsyncClient, db_session: AsyncSession) -> None:
    provider = await make_provider(db_session)
    h, admin = (
        auth_headers(provider),
        auth_headers(await make_user(db_session, role=UserRole.admin)),
    )
    tour = await make_tour(db_session, provider)
    mine, theirs = f"/api/v1/provider/tours/{tour.id}", f"/api/v1/admin/tours/{tour.id}"
    assert (await client.get(mine, headers=h)).json()["submitted_at"] is None
    await client.post(f"{mine}/submit-review", headers=h)
    seen = (await client.get(theirs, headers=admin)).json()["submitted_at"]
    assert datetime.fromisoformat(seen).tzinfo is not None

    # Another admin rejects it, and the provider changes it and sends it again.
    await client.post(f"{theirs}/reject", headers=admin, json={"reason": "Fix the title"})
    await client.patch(mine, headers=h, json={"title": "Something else"})
    await client.post(f"{mine}/submit-review", headers=h)
    r = await client.post(f"{theirs}/approve", headers=admin, json={"submitted_at": seen})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "TOUR_CHANGED")
    current = r.json()["error"]["details"]["submitted_at"]
    assert datetime.fromisoformat(current) > datetime.fromisoformat(seen)

    r = await client.post(f"{theirs}/approve", headers=admin, json={"submitted_at": current})
    assert (r.status_code, r.json()["status"]) == (200, "published")


async def test_approving_without_a_version_still_works(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    tour = await make_tour(
        db_session, await make_provider(db_session), status=TourStatus.pending_review
    )
    admin = auth_headers(await make_user(db_session, role=UserRole.admin))
    r = await client.post(f"/api/v1/admin/tours/{tour.id}/approve", headers=admin)
    assert (r.status_code, r.json()["status"]) == (200, "published")


async def test_resubmitting_a_profile_records_where_from(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    provider = await make_provider(db_session, approval_status=ApprovalStatus.rejected)
    r = await client.post("/api/v1/provider/profile/resubmit", headers=auth_headers(provider))
    assert r.status_code == 200
    stmt = select(AuditEvent).where(AuditEvent.action == "provider.resubmitted")
    event = (await db_session.execute(stmt)).scalar_one()
    assert str(event.ip_address) == "127.0.0.1"


# --- sample data -----------------------------------------------------------------


async def test_seed_adds_one_review(
    client: AsyncClient, db_session: AsyncSession, media_root: Path
) -> None:
    storage = LocalStorage(str(media_root), "http://test/media")
    assert (await seed(db_session, storage, "Passw0rd!"))["reviews"] == 1
    review = (await db_session.execute(select(Review))).scalar_one()
    body = (await client.get(f"/api/v1/tours/{review.tour_id}")).json()
    assert (body["review_count"], body["average_rating"]) == (1, "5.00")
    # A database seeded before reviews existed gets one on the next run.
    await db_session.delete(review)
    await db_session.flush()
    added = await seed(db_session, storage, "Passw0rd!")
    assert {k: v for k, v in added.items() if v} == {"reviews": 1}
    # Trips completed while trying the app do not collect sample reviews.
    await db_session.execute(
        update(Booking).values(
            status=BookingStatus.completed, completed_at=utc_now(), completed_by="provider"
        )
    )
    assert not any((await seed(db_session, storage, "Passw0rd!")).values())


async def test_seed_waits_for_a_tour_that_is_changing(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    storage = LocalStorage(str(tmp_path), "http://test")
    async with sessions() as s:
        await seed(s, storage, "Passw0rd!")
        await s.execute(delete(Review))
        await s.execute(delete(Booking))
        await s.commit()
    async with sessions() as changing, sessions() as seeding:
        stmt = select(Tour).where(Tour.status == TourStatus.published).with_for_update()
        tours = list((await changing.execute(stmt)).scalars())
        for tour in tours:
            tour.booking_count = 7
        await changing.flush()
        task = asyncio.create_task(seed(seeding, storage, "Passw0rd!"))
        await asyncio.sleep(1)
        assert not task.done()
        await changing.commit()
        await task
    async with sessions() as s:
        counts = (await s.execute(select(Tour.booking_count).where(Tour.booking_count > 0))).all()
        assert sorted(c for (c,) in counts)[-2:] == [
            9,
            9,
        ]  # two travelers added to 7, not to a stale 0
