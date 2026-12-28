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
    from starlette.types import ASGIApp, Receive, Scope, Send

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
    """For each size of the browser, a provider with one tour for e2e/payment.journey.ts, which
    switches online payments on, one with two paid bookings that are over for
    e2e/payout.journey.ts, and one with a date that sells fast for e2e/suggestion.journey.ts.
    The other journeys book with a provider who gets the money on the day."""
    from sqlalchemy import select

    from app.core.security import hash_password
    from app.modules.catalog.models import Category, Destination
    from app.modules.users.models import ApprovalStatus, UserRole
    from scripts import seed

    categories = {row.name: row for row in await session.scalars(select(Category))}
    destinations = {row.name: row for row in await session.scalars(select(Destination))}
    index = len(seed.TOURS)
    names = {"paid": "Luxor Felucca", "payout": "Aswan Sunset", "suggest": "Karnak Lights"}
    for kind, name in names.items():
        for size in ("Desktop", "Phone"):
            user, _ = await seed.add_account(
                session,
                f"e2e-{kind}-{size.lower()}@example.com",
                f"{kind.title()} {size}",
                UserRole.provider,
                hash_password(PASSWORD),
                (f"{kind.title()} Trails {size}", ApprovalStatus.approved),
            )
            assert user.provider_profile is not None
            sample = seed.Sample(f"{name} {size}", "City Tours", "Luxor", 1, "65.00")
            await seed.add_tour(
                session, storage, user.provider_profile.id, index, sample, categories, destinations
            )
            index += 1
            if kind == "payout":
                await seed_ended(session, sample.title)
            if kind == "suggest":
                await seed_busy(session, sample.title)
    await session.commit()


async def seed_busy(session: AsyncSession, title: str) -> None:
    """Accepted bookings for 9 of the 12 places on the tour's third date, four weeks ahead."""
    from sqlalchemy import select

    from app.modules.bookings.models import Booking, BookingStatus
    from app.modules.cancellation.service import policy_terms
    from app.modules.tours.models import Tour, TourDate
    from app.modules.users.models import User

    tour = (await session.scalars(select(Tour).where(Tour.title == title))).one()
    query = select(TourDate).where(TourDate.tour_id == tour.id).order_by(TourDate.date)
    date = (await session.scalars(query)).all()[2]
    emails = ["seed-traveler@example.com", "seed-traveler-2@example.com"]
    travelers = (await session.scalars(select(User).where(User.email.in_(emails)))).all()
    assert tour.cancellation_policy_id is not None
    terms = (await policy_terms(session, tour.cancellation_policy_id)).model_dump(mode="json")
    for traveler, people in zip(travelers, (5, 4), strict=True):
        session.add(
            Booking(
                tour_id=tour.id,
                tour_date_id=date.id,
                traveler_id=traveler.id,
                number_of_travelers=people,
                unit_price=tour.price_per_person,
                total_price=tour.price_per_person * people,
                status=BookingStatus.accepted,
                contact_name=traveler.name,
                contact_email=traveler.email,
                cancellation_terms=terms,
            )
        )
        date.reserved_capacity += people


async def seed_ended(session: AsyncSession, title: str) -> None:
    """Two bookings of a tour that were paid online and ended before the waiting time of 14 days."""
    from decimal import Decimal

    from sqlalchemy import select

    from app.core.clock import utc_today
    from app.modules.bookings.models import Booking, BookingStatus
    from app.modules.cancellation.service import policy_terms
    from app.modules.payments.models import Payment
    from app.modules.tours.models import Tour, TourDate, TourStatus
    from app.modules.tours.pricing import price_of
    from app.modules.tours.times import place, start_of
    from app.modules.users.models import User

    tour = (await session.scalars(select(Tour).where(Tour.title == title))).one()
    traveler = (
        await session.scalars(select(User).where(User.email == "seed-traveler@example.com"))
    ).one()
    assert tour.cancellation_policy_id is not None
    tour.status = TourStatus.archived  # the public list stays as the other journeys expect it
    for days, people in ((30, 1), (25, 2)):
        date = TourDate(
            tour_id=tour.id,
            date=utc_today() - timedelta(days=days),
            start_time=start_of(tour),
            capacity=12,
            reserved_capacity=people,
        )
        place(date, tour)
        session.add(date)
        await session.flush()
        price = price_of(tour, date) * people
        booking = Booking(
            tour_id=tour.id,
            tour_date_id=date.id,
            traveler_id=traveler.id,
            number_of_travelers=people,
            unit_price=price_of(tour, date),
            total_price=price,
            status=BookingStatus.completed,
            completed_at=date.ends_at,
            completed_by="provider",
            contact_name=traveler.name,
            contact_email=traveler.email,
            payment_required=True,
            commission_percent=10,
            cancellation_terms=(
                await policy_terms(session, tour.cancellation_policy_id)
            ).model_dump(mode="json"),
        )
        session.add(booking)
        await session.flush()
        session.add(
            Payment(
                reference_type="booking",
                reference_id=booking.id,
                payer_id=traveler.id,
                payee_id=tour.provider_id,
                mode="test",
                price_minor=int(price * 100),
                price_currency="USD",
                rate=Decimal(50),
                rate_day=utc_today() - timedelta(days=days + 5),
                amount_minor=int(price * 100) * 50,
                currency="EGP",
                commission_percent=10,
                state="paid",
                paid_at=date.starts_at - timedelta(days=5),
            )
        )


# What the AI would read in these sentences (frontend/e2e/search.journey.ts). There is none here.
READINGS: dict[str, dict[str, Any]] = {
    "رحلة إلى الأقصر لشخصين مع مرشد يتكلم الإنجليزية": {
        "destination": "Luxor", "group_size": 2, "features": ["english_guide"], "words": "guide",
    },
    "a sushi class in tokyo": {"words": "sushi class", "destination": "Tokyo"},
}  # fmt: skip


async def fill() -> None:
    from app.core.config import get_settings
    from app.core.db import create_engine_from_settings, create_sessionmaker
    from app.core.storage import LocalStorage
    from app.integrations.payments import payments_context
    from app.integrations.search import search_context
    from app.modules.payments.api import catch_up
    from scripts.create_admin import create_admin
    from scripts.seed import seed

    settings = get_settings()
    engine = create_engine_from_settings(settings)
    try:
        sessions = create_sessionmaker(engine)
        async with sessions() as session:
            await create_admin(session, ADMIN_EMAIL, PASSWORD, "Journey Admin")
            storage = LocalStorage(settings.media_root, settings.media_base_url)
            await seed(session, storage, PASSWORD)
            await seed_paid(session, storage)
            await seed_visits(session)

        found_by = search_context(settings, None, sessions, lambda: None)
        await found_by.index.compare(sessions)
        for sentence, reading in READINGS.items():
            await found_by.answers.save(sentence, datetime.now(UTC).date(), reading=reading)

        async def nobody(*_: str) -> None: ...

        # The API does this every few minutes: here the payouts' journey can't wait for it.
        await catch_up(sessions, payments_context(settings, None, nobody))
    finally:
        await engine.dispose()


def bucket_beside(api: "ASGIApp", photos: _Path) -> "ASGIApp":
    """Hosted, photos come from a bucket and never pass the API. Here the bucket is beside the
    API, so a page full of photos doesn't use up the requests the API allows at once."""
    from starlette.applications import Starlette
    from starlette.routing import Mount
    from starlette.staticfiles import StaticFiles

    bucket = Starlette(routes=[Mount("/media", StaticFiles(directory=photos, check_dir=False))])

    async def serve(scope: "Scope", receive: "Receive", send: "Send") -> None:
        photo = scope["type"] == "http" and scope["path"].startswith("/media/")
        await (bucket if photo else api)(scope, receive, send)

    return serve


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
        # The website's security headers allow photos from the hosted bucket only
        # (frontend/public/_headers). The tests answer its address themselves.
        "MEDIA_BASE_URL": "https://br-small-tooth-bhni2nrh.storage.c-10.eu-central-1.aws.neon.tech/media",
    }
    asyncio.run(recreate(url))

    import uvicorn

    from app.main import create_app
    from scripts.migrate import main as migrate

    migrate()
    asyncio.run(fill())
    port = int(os.environ.get("E2E_API_PORT", "8010"))
    uvicorn.run(
        bucket_beside(create_app(), folder / "media"), host="127.0.0.1", port=port, access_log=False
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
