"""Serve the API with a fresh database for the website's browser tests (frontend/e2e).

    python scripts/serve_journeys.py

Drops and recreates the database in E2E_DATABASE_URL, fills it with the sample data and an
admin, and serves it on E2E_API_PORT. It refuses any database whose name does not end in _e2e."""

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # allow `python scripts/x.py`

import asyncio
import os
import random
import shutil
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import asyncpg
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import AsyncSession

if TYPE_CHECKING:
    from app.core.storage import Storage

DEFAULT_URL = "postgresql+asyncpg://tpm:tpm@localhost:5433/tpm_e2e"
ADMIN_EMAIL = "e2e-admin@example.com"
# Only ever in this database, which lives on a developer's machine or a CI runner.
PASSWORD = "Passw0rd!"


def refuse_reason(url: URL) -> str | None:
    if url.host not in ("localhost", "127.0.0.1", "::1"):
        return "E2E_DATABASE_URL does not point at this machine."
    if not (url.database or "").replace("_", "").isalnum() or not str(url.database).endswith(
        "_e2e"
    ):
        return "The name of the database in E2E_DATABASE_URL must end in _e2e: it gets deleted."
    if url.query:  # it can name another host and database
        return "E2E_DATABASE_URL must not have anything after a question mark."
    return None


async def recreate(url: URL) -> None:
    connection = await asyncpg.connect(
        host=url.host, port=url.port, user=url.username, password=url.password, database="postgres"
    )
    try:
        # The name was checked above: letters, digits and underscores.
        await connection.execute(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)')
        await connection.execute(f'CREATE DATABASE "{url.database}"')
    finally:
        await connection.close()


async def seed_visits(session: AsyncSession) -> None:
    """Six weeks of visits before today, so that the reports have something to show. Made from
    events with the real code; then the events go, so the health report only has the tests' own."""
    from sqlalchemy import delete, insert, select

    from app.analytics_config import ANALYTICS
    from app.modules.analytics.models import AnalyticsEvent
    from app.modules.analytics.rollup import roll_up_day
    from app.modules.tours.models import Tour, TourStatus

    chance = random.Random(7)  # the same numbers every time
    tours = (
        await session.execute(
            select(Tour.id, Tour.provider_id, Tour.price_per_person)
            .where(Tour.status == TourStatus.published)
            .order_by(Tour.title)
        )
    ).all()
    now = datetime.now(UTC)
    for ago in range(42, 0, -1):
        noon = (now - timedelta(days=ago)).replace(hour=12)
        rows = []

        def add(name: str, visit: bytes | None, tour: Any = None, **props: Any) -> None:
            rows.append(  # noqa: B023
                {
                    "id": uuid4(),
                    "day": noon.date(),  # noqa: B023
                    "occurred_at": noon,  # noqa: B023
                    "name": name,
                    "source": "web" if visit else "server",
                    "visit": visit,
                    "owner_id": tour.provider_id if tour else None,
                    "subject_id": tour.id if tour else None,
                    "country": chance.choice(["EG", "EG", "DE", "US", None]),
                    "device": chance.choice(["phone", "phone", "computer", "tablet"]),
                    "channel": chance.choice(["search", "search", "direct", "social", "other"]),
                    "props": props,
                }
            )

        for _ in range(chance.randint(8, 40)):
            visit = uuid4().bytes[:12]
            add("page_opened", visit, page="tours")
            place = chance.choice(["luxor", "luxor", "cairo", "siwa-oasis", None])
            found = "0" if place == "siwa-oasis" else "1-5"
            add("tours_searched", visit, destination=place, category=None, results=found)
            tour = tours[min(chance.randrange(len(tours)), chance.randrange(len(tours)))]
            steps = [("tour_viewed", 0.4), ("booking_form_opened", 0.8), ("quote_seen", 0.6)]
            for name, goes_on in steps:
                add(name, visit, tour)
                if chance.random() > goes_on:
                    break
            else:
                if chance.random() < 0.1:
                    add("booking_refused", visit, tour, reason="sold_out")
                    continue
                add("booking_sent", visit, tour)
                group = chance.randint(1, 6)
                price = tour.price_per_person
                value = {"currency": "USD", "group": group, "value": str(price * group)}
                add("booking_requested", None, tour, **value)
                if chance.random() < 0.7:
                    add("booking_accepted", None, tour, **value)
        await session.execute(insert(AnalyticsEvent), rows)
        await roll_up_day(session, ANALYTICS, noon.date(), now + timedelta(days=3))  # final
    await session.execute(delete(AnalyticsEvent))
    await session.commit()


async def seed_paid(session: AsyncSession, storage: "Storage") -> None:
    """A provider with one tour for each size of e2e/payment.journey.ts, which switches online
    payments on. The other journeys book with a provider who gets the money on the day."""
    from sqlalchemy import select

    from app.core.security import hash_password
    from app.modules.catalog.models import Category, Destination
    from app.modules.users.models import ApprovalStatus, UserRole
    from scripts import seed

    categories = {row.name: row for row in await session.scalars(select(Category))}
    destinations = {row.name: row for row in await session.scalars(select(Destination))}
    for index, size in enumerate(("Desktop", "Phone"), len(seed.TOURS)):
        user, _ = await seed.add_account(
            session,
            f"e2e-paid-{size.lower()}@example.com",
            f"Paid {size}",
            UserRole.provider,
            hash_password(PASSWORD),
            (f"Paid Trails {size}", ApprovalStatus.approved),
        )
        assert user.provider_profile is not None
        sample = seed.Sample(f"Luxor Felucca {size}", "City Tours", "Luxor", 1, "65.00")
        await seed.add_tour(
            session, storage, user.provider_profile.id, index, sample, categories, destinations
        )
    await session.commit()


async def fill() -> None:
    from app.core.config import get_settings
    from app.core.db import create_engine_from_settings, create_sessionmaker
    from app.core.storage import LocalStorage
    from scripts.create_admin import create_admin
    from scripts.seed import seed

    settings = get_settings()
    engine = create_engine_from_settings(settings)
    try:
        async with create_sessionmaker(engine)() as session:
            await create_admin(session, ADMIN_EMAIL, PASSWORD, "Journey Admin")
            storage = LocalStorage(settings.media_root, settings.media_base_url)
            await seed(session, storage, PASSWORD)
            await seed_paid(session, storage)
            await seed_visits(session)
    finally:
        await engine.dispose()


def main() -> int:
    url = make_url(os.environ.get("E2E_DATABASE_URL", DEFAULT_URL))
    if reason := refuse_reason(url):
        print(reason, file=sys.stderr)
        return 2
    from app.core.config import Settings

    # Always the same folder: whoever stops this gives it no time to tidy up.
    folder = _Path(tempfile.gettempdir()) / "tpm-journeys"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(exist_ok=True)
    # Away from the developer's .env, whose settings could send real emails.
    os.chdir(folder)
    for setting in Settings.model_fields:  # also not from the shell
        os.environ.pop(setting.upper(), None)
    os.environ |= {
        "ENVIRONMENT": "test",  # without rate limits
        "DATABASE_URL": url.render_as_string(hide_password=False),
        "JWT_SECRET": "only-for-browser-tests-on-this-machine",
        "REFRESH_COOKIE_SECURE": "false",
        # As hosted: only the website's server may call the API (frontend/playwright.config.ts).
        "EDGE_SECRETS": "only-for-browser-tests-on-this-machine",
        "ORIGIN_LOCK": "enforce",
        "LOG_LEVEL": "WARNING",
        # A payment page of our own, without money. Payers come back to the website.
        "SITE_URL": "http://localhost:8788",
        "PAYMENTS": "test",
        "PAYMENTS_GATEWAY": "fake",
        "PAYOUT_DETAILS_KEY": "only-for-browser-tests-on-this-machine",
        "MEDIA_ROOT": str(folder / "media"),
        "MEDIA_LOCAL_PRIVATE_ROOT": str(folder / "media-private"),
        # The website's security headers allow photos from https only. The tests answer
        # this address themselves.
        "MEDIA_BASE_URL": "https://photos.example/media",
    }
    asyncio.run(recreate(url))

    import uvicorn

    from app.main import create_app
    from scripts.migrate import main as migrate

    migrate()
    asyncio.run(fill())
    port = int(os.environ.get("E2E_API_PORT", "8010"))
    uvicorn.run(create_app(), host="127.0.0.1", port=port, access_log=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
