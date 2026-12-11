from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import CatalogStatus, Category, Destination


async def test_public_categories_active_sorted(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add_all(
        [
            Category(name="Snorkeling", slug="snorkeling"),
            Category(name="Adventure", slug="adventure"),
            Category(name="Hidden", slug="hidden", status=CatalogStatus.inactive),
        ]
    )
    await db_session.flush()
    r = await client.get("/api/v1/categories")
    assert r.status_code == 200
    assert [c["name"] for c in r.json()] == ["Adventure", "Snorkeling"]


async def test_public_destinations_active_sorted(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add_all(
        [
            Destination(name="Luxor", slug="luxor", country_code="EG"),
            Destination(name="Dubai", slug="dubai", country_code="AE"),
            Destination(name="Old", slug="old", country_code="EG", status=CatalogStatus.inactive),
        ]
    )
    await db_session.flush()
    r = await client.get("/api/v1/destinations")
    assert [d["slug"] for d in r.json()] == ["dubai", "luxor"]
    assert r.json()[0]["country_code"] == "AE"
