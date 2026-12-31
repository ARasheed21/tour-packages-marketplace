from datetime import timedelta
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_today
from app.core.storage import LocalStorage
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.catalog.models import Category
from app.modules.reviews.models import Review
from app.modules.tours.models import Tour, TourDate, TourFeature, TourStatus
from app.modules.users.models import ApprovalStatus, ProviderProfile, UserRole
from app.tour_features import FEATURE_KEYS
from scripts.seed import (
    DATE_WEEKS,
    DEFAULT_PASSWORD,
    PENDING_PROVIDER,
    PROVIDER,
    SECOND_TRAVELER,
    TRAVELER,
    refuse_reason,
    seed,
    somebody_elses,
    top_up_dates,
)
from tests.factories import make_user

LOGIN = "/api/v1/auth/login"


def _count_files(root: Path) -> int:
    return len(list(root.rglob("*.webp")))


async def test_seed_fills_the_marketplace_once(
    client: AsyncClient, db_session: AsyncSession, media_root: Path
) -> None:
    # A category the developer already made by hand must be reused, not duplicated.
    db_session.add(Category(name="adventure", slug="my-own-slug"))
    await db_session.flush()
    storage = LocalStorage(str(media_root), "http://test/media")

    first = await seed(db_session, storage, "Passw0rd!")
    assert first["tours"] >= 10
    statuses = set((await db_session.execute(select(Tour.status))).scalars())
    assert statuses >= {
        TourStatus.published,
        TourStatus.draft,
        TourStatus.pending_review,
        TourStatus.rejected,
    }
    approvals = set((await db_session.execute(select(ProviderProfile.approval_status))).scalars())
    assert approvals == {ApprovalStatus.approved, ApprovalStatus.pending}

    page = (await client.get("/api/v1/tours", params={"limit": 100})).json()["items"]
    assert len(page) >= 8
    for tour in page:
        assert (await client.get(tour["cover_image"]["url"])).status_code == 200
        assert (await client.get(f"/api/v1/tours/{tour['id']}/dates")).json()
    assert set(await db_session.scalars(select(TourFeature.feature))) <= FEATURE_KEYS
    assert (await client.get("/api/v1/tours", params={"features": "hotel_pickup"})).json()["items"]

    for email in (PROVIDER, PENDING_PROVIDER, TRAVELER, SECOND_TRAVELER):
        r = await client.post(LOGIN, json={"email": email, "password": "Passw0rd!"})
        assert r.status_code == 200, email

    files = _count_files(media_root)
    second = await seed(db_session, storage, "Passw0rd!")
    assert set(second.values()) == {0}
    assert _count_files(media_root) == files
    total = (await db_session.execute(select(func.count()).select_from(Tour))).scalar_one()
    assert total == first["tours"]


async def test_seeded_draft_can_be_submitted(
    client: AsyncClient, db_session: AsyncSession, media_root: Path
) -> None:
    await seed(db_session, LocalStorage(str(media_root), "http://test/media"), "Passw0rd!")
    r = await client.post(LOGIN, json={"email": PROVIDER, "password": "Passw0rd!"})
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    mine = "/api/v1/provider/tours"
    draft = (await client.get(mine, headers=h, params={"status": "draft"})).json()["items"][0]
    r = await client.post(f"{mine}/{draft['id']}/submit-review", headers=h)
    assert (r.status_code, r.json().get("status")) == (200, "pending_review")


async def test_seed_adds_sample_bookings(
    client: AsyncClient, db_session: AsyncSession, media_root: Path
) -> None:
    storage = LocalStorage(str(media_root), "http://test/media")
    await seed(db_session, storage, "Passw0rd!")
    # A database that was seeded before bookings existed gets them on the next run.
    await db_session.execute(delete(Review))
    await db_session.execute(delete(Booking))
    await db_session.execute(update(TourDate).values(reserved_capacity=0))
    await db_session.execute(update(Tour).values(booking_count=0))
    added = await seed(db_session, storage, "Passw0rd!")
    assert {k: v for k, v in added.items() if v} == {"bookings": 6, "reviews": 1}
    assert (await seed(db_session, storage, "Passw0rd!"))["bookings"] == 0

    everything = []
    for email, reviewed in ((TRAVELER, True), (SECOND_TRAVELER, False)):
        r = await client.post(LOGIN, json={"email": email, "password": "Passw0rd!"})
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        items = (await client.get("/api/v1/me/bookings", headers=h)).json()["items"]
        assert sorted(b["status"] for b in items) == ["accepted", "completed", "pending"]
        finished = next(b for b in items if b["status"] == BookingStatus.completed)
        assert (finished["review"] is not None) is reviewed
        everything += items
    reserved = (await db_session.execute(select(func.sum(TourDate.reserved_capacity)))).scalar()
    assert reserved == sum(b["number_of_travelers"] for b in everything)
    assert (await db_session.execute(select(func.sum(Tour.booking_count)))).scalar() == 4
    r = await client.post(LOGIN, json={"email": PROVIDER, "password": "Passw0rd!"})
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    pending = next(b["id"] for b in items if b["status"] == BookingStatus.pending)
    r = await client.post(f"/api/v1/provider/bookings/{pending}/accept", headers=h)
    assert r.status_code == 200


@pytest.mark.parametrize(
    ("environment", "url", "refused"),
    [
        ("local", "postgresql+asyncpg://u:p@localhost:5433/tpm", False),
        ("test", "postgresql+asyncpg://u:p@127.0.0.1/tpm", False),
        ("local", "postgresql+asyncpg://u:p@db:5432/tpm", False),
        ("local", "postgresql+asyncpg://u:p@ep-x.neon.tech/tpm", True),
        ("staging", "postgresql+asyncpg://u:p@localhost/tpm", True),
        ("production", "postgresql+asyncpg://u:p@localhost/tpm", True),
    ],
)
def test_only_runs_against_a_local_database(environment: str, url: str, refused: bool) -> None:
    assert (refuse_reason(environment, url) is not None) is refused


NEON = "postgresql+asyncpg://u:p@ep-x.neon.tech/tpm"
OWN = "a-password-of-our-own"


@pytest.mark.parametrize(
    ("environment", "sample_data", "password", "refused"),
    [
        ("staging", True, OWN, False),
        ("staging", True, DEFAULT_PASSWORD, True),
        ("staging", True, "short", True),
        ("staging", False, OWN, True),
        ("production", True, OWN, True),  # the setting ended up on the live site
    ],
)
def test_hosted_only_on_staging_with_its_own_password(
    environment: str, sample_data: bool, password: str, refused: bool
) -> None:
    reason = refuse_reason(environment, NEON, sample_data, password)
    assert (reason is not None) is refused
    assert reason is None or password not in reason or password == "short"


async def test_a_database_of_real_people_is_recognised(
    db_session: AsyncSession, media_root: Path
) -> None:
    assert not await somebody_elses(db_session)  # empty
    await make_user(db_session, role=UserRole.admin)
    assert not await somebody_elses(db_session)  # as entrypoint.sh leaves a new one
    await make_user(db_session, email="somebody@example.org")
    assert await somebody_elses(db_session)
    with db_session.no_autoflush:
        impostor = await make_user(db_session, email=PROVIDER)
    assert await somebody_elses(db_session)  # the address of the sample, and nothing else of it
    await db_session.delete(impostor)
    await db_session.flush()
    await seed(db_session, LocalStorage(str(media_root), "http://test/media"), OWN)
    assert not await somebody_elses(db_session)  # testers join the sample's people


async def test_there_is_always_a_date_to_book(db_session: AsyncSession, media_root: Path) -> None:
    await seed(db_session, LocalStorage(str(media_root), "http://test/media"), OWN)
    assert await top_up_dates(db_session) == 0
    tours = await db_session.scalar(
        select(func.count()).select_from(Tour).where(Tour.status == TourStatus.published)
    )
    assert tours
    in_a_week = TourDate.date == utc_today() + timedelta(weeks=1)
    published = TourDate.tour_id.in_(select(Tour.id).where(Tour.status == TourStatus.published))
    # Sold out: another one nearby.
    await db_session.execute(
        update(TourDate).where(in_a_week, published).values(reserved_capacity=TourDate.capacity)
    )
    assert await top_up_dates(db_session) == tours
    assert await top_up_dates(db_session) == 0
    # All of them have passed.
    await db_session.execute(delete(Review))
    await db_session.execute(delete(Booking))
    await db_session.execute(delete(TourDate).where(published))
    assert await top_up_dates(db_session) == tours * len(DATE_WEEKS)
