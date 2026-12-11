from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.storage import LocalStorage
from app.modules.catalog.models import Category
from app.modules.tours.models import Tour, TourStatus
from app.modules.users.models import ApprovalStatus, ProviderProfile
from scripts.seed import PENDING_PROVIDER, PROVIDER, TRAVELER, refuse_reason, seed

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

    for email in (PROVIDER, PENDING_PROVIDER, TRAVELER):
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
