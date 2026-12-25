"""Price suggestions: asking for them, saying no, and using one."""

import asyncio
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.core.errors import AppError
from app.modules.audit.models import AuditEvent
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.catalog.models import Category, Destination
from app.modules.pricing.models import PriceLowest, PriceSuggestion, SuggestionStatus
from app.modules.pricing.retention import KEEP, clean_up_suggestions
from app.modules.pricing.service import MAX_DATES, PricingService
from app.modules.settings.models import PlatformSetting
from app.modules.tours.models import PriceChange, Tour, TourDate, TourDateStatus, TourStatus
from app.modules.users.models import ApprovalStatus, ProviderProfile, User
from tests.factories import (
    make_booking,
    make_catalog,
    make_provider,
    make_tour,
    make_tour_date,
    make_user,
)
from tests.helpers import auth_headers

API = "/api/v1/provider"
DAY = timedelta(days=1)
S = SuggestionStatus
Sessions = async_sessionmaker[AsyncSession]


async def book(
    session: AsyncSession, tour: Tour, date: TourDate, *travelers: int, **fields: Any
) -> list[Booking]:
    fields = {"status": BookingStatus.accepted} | fields
    return [
        await make_booking(session, await make_user(session), tour, date, travelers=n, **fields)
        for n in travelers
    ]


class World:
    """A live tour at $120 with a date three weeks away, 15 of 20 places sold."""

    def __init__(self, client: AsyncClient, session: AsyncSession) -> None:
        self.client, self.session = client, session

    category: Category
    destination: Destination
    provider: User
    tour: Tour
    date: TourDate

    async def setup(self) -> None:
        s = self.session
        self.category, self.destination = await make_catalog(s)
        self.provider = await make_provider(s)
        self.tour = await make_tour(
            s,
            self.provider,
            status=TourStatus.published,
            category=self.category,
            destination=self.destination,
            price_per_person=Decimal(120),
        )
        self.date = await self.add_date()
        await book(s, self.tour, self.date, 6, 5, 4)

    async def add_date(self, days: int = 22, **fields: Any) -> TourDate:
        # 22 calendar days ahead at 00:00 UTC is 21 whole days from now.
        return await make_tour_date(
            self.session, self.tour, days_from_now=days, **{"capacity": 20} | fields
        )

    async def others(self, *prices: int) -> list[Tour]:
        return [
            await make_tour(
                self.session,
                await make_provider(self.session, business_name=f"Secret Rival {i}"),
                status=TourStatus.published,
                category=self.category,
                destination=self.destination,
                price_per_person=Decimal(price),
                title=f"Hidden Gem {i}",
            )
            for i, price in enumerate(prices)
        ]

    async def ask(self, user: User | None = None) -> Response:
        return await self.client.post(
            f"{API}/tours/{self.tour.id}/price-suggestions",
            headers=auth_headers(user or self.provider),
        )

    async def item(self, date: TourDate | None = None) -> dict[str, Any]:
        r = await self.ask()
        assert r.status_code == 200, r.text
        (found,) = [
            i for i in r.json()["items"] if i["tour_date_id"] == str((date or self.date).id)
        ]
        assert (found["suggestion"] is None) != (found["none"] is None)
        return dict(found)

    async def suggestion(self, date: TourDate | None = None) -> dict[str, Any]:
        found = (await self.item(date))["suggestion"]
        assert found is not None
        return dict(found)

    async def reason(self, date: TourDate | None = None) -> str:
        found = (await self.item(date))["none"]
        assert found is not None and found["message"]
        return str(found["reason"])

    async def answer(
        self, what: str, id: str, user: User | None = None, **body: Any
    ) -> tuple[int, str | None]:
        """The status, and the error code if there is one."""
        r = await self.client.post(
            f"{API}/price-suggestions/{id}/{what}",
            headers=auth_headers(user or self.provider),
            **({"json": body} if what == "dismiss" else {}),
        )
        return r.status_code, r.json()["error"]["code"] if r.status_code >= 400 else None

    async def saved(self) -> list[tuple[str, Decimal]]:
        stmt = select(PriceSuggestion).order_by(PriceSuggestion.id)
        rows = await self.session.scalars(stmt.execution_options(populate_existing=True))
        return [(r.status, r.suggested_price) for r in rows]

    async def change(self, id: str, **values: Any) -> None:
        await self.session.execute(
            update(PriceSuggestion).where(PriceSuggestion.id == id).values(**values)
        )

    async def price(self) -> Decimal | None:
        await self.session.refresh(self.date)
        return self.date.price_per_person


@pytest.fixture
async def world(client: AsyncClient, db_session: AsyncSession) -> World:
    world = World(client, db_session)
    await world.setup()
    return world


OUTDATED = (409, "SUGGESTION_OUTDATED")


# --- asking --------------------------------------------------------------------------


async def test_the_example_from_the_design(world: World) -> None:
    await world.others(130, 140, 145, 150, 155, 160, 170)
    r = await world.ask()
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["enabled"], body["lowest_price"], len(body["items"])) == (True, None, 1)
    found = body["items"][0]["suggestion"]
    assert (found["current_price"], found["suggested_price"]) == ("120.00", "135.00")
    assert (found["currency"], found["evidence"]) == ("USD", "good")
    assert found["reasons"] == [
        {"code": "filling_fast", "message": "15 of 20 places are sold with 21 days left."},
        {"code": "below_similar", "message": "Similar tours cost about $150."},
    ]
    saved = (await world.session.scalars(select(PriceSuggestion))).one()
    assert saved.provider_id == world.tour.provider_id
    assert (saved.engine_version, saved.policy_version) == ("0.1.0", "2026-12-25")
    assert saved.expires_at - saved.created_at == timedelta(hours=48)
    facts = saved.facts
    assert (facts["price"], facts["sold"], facts["similar_price"]) == ("120.00", 15, "150.00")
    assert await world.price() is None  # nothing changes by itself


async def test_asking_twice_keeps_one_suggestion(world: World) -> None:
    assert await world.suggestion() == await world.suggestion()
    assert await world.saved() == [(S.open, 130)]


async def test_a_new_booking_replaces_the_suggestion(world: World) -> None:
    date = await world.add_date(40)
    await book(world.session, world.tour, date, 6, 5)
    first = await world.suggestion(date)
    assert (first["suggested_price"], first["reasons"][0]["code"]) == ("125.00", "filling_early")
    await book(world.session, world.tour, date, 4)
    second = await world.suggestion(date)
    assert (second["suggested_price"], second["reasons"][0]["code"]) == ("130.00", "filling_fast")
    old = await world.session.get_one(PriceSuggestion, first["id"], populate_existing=True)
    assert (old.status, old.answered_at) == (S.expired, None)


async def test_the_same_price_a_booking_later_says_the_new_numbers(world: World) -> None:
    first = await world.suggestion()
    await book(world.session, world.tour, world.date, 2)
    second = await world.suggestion()
    assert second["id"] == first["id"]
    assert second["reasons"][0]["message"].startswith("17 of 20 places")
    saved = await world.session.get_one(PriceSuggestion, first["id"], populate_existing=True)
    assert saved.facts["sold"] == 17


async def test_the_saved_facts_are_the_latest(world: World) -> None:
    first = await world.suggestion()
    # A request takes places, and no sentence says so.
    world.date.reserved_capacity += 3
    await world.session.flush()
    assert (await world.suggestion())["id"] == first["id"]
    saved = await world.session.get_one(PriceSuggestion, first["id"], populate_existing=True)
    assert saved.facts["places_left"] == world.date.available_capacity
    world.date.reserved_capacity -= 1
    await world.session.flush()
    assert await world.answer("use", first["id"]) == (200, None)
    await world.session.refresh(saved)
    await world.session.refresh(world.date)
    assert saved.facts["places_left"] == world.date.available_capacity


async def test_an_open_suggestion_ends_with_its_reason(world: World) -> None:
    await world.suggestion()
    await book(world.session, world.tour, world.date, 5)
    assert await world.reason() == "sold_out"
    assert await world.saved() == [(S.expired, 130)]


async def test_after_48_hours_there_is_a_new_one(world: World) -> None:
    first = await world.suggestion()
    await world.change(first["id"], expires_at=utc_now())
    second = await world.suggestion()
    assert second["id"] != first["id"]
    assert await world.saved() == [(S.expired, 130), (S.open, 130)]


async def test_which_dates_are_in_the_answer(world: World) -> None:
    later = await world.add_date(60)
    soon = await world.add_date(2)
    await world.add_date(-1)
    await world.add_date(30, status=TourDateStatus.closed)
    items = (await world.ask()).json()["items"]
    assert [i["tour_date_id"] for i in items] == [str(d.id) for d in (soon, world.date, later)]
    assert [(i["none"] or {}).get("reason") for i in items] == ["too_close", None, "no_rule"]


async def test_at_most_100_dates(world: World) -> None:
    for i in range(MAX_DATES):
        await world.add_date(30 + i)
    items = (await world.ask()).json()["items"]
    assert (len(items), items[0]["tour_date_id"]) == (100, str(world.date.id))


async def test_closing_a_date_ends_its_suggestion(world: World) -> None:
    await world.suggestion()
    world.date.status = TourDateStatus.closed
    await world.session.flush()
    assert (await world.ask()).json()["items"] == []
    assert await world.saved() == [(S.expired, 130)]


@pytest.mark.parametrize("status", set(TourStatus) - {TourStatus.published})
async def test_only_live_tours_get_suggestions(world: World, status: TourStatus) -> None:
    world.tour.status = status
    await world.session.flush()
    r = await world.ask()
    assert (r.status_code, r.json()["enabled"], r.json()["items"]) == (200, True, [])


async def test_a_draft_without_anything_can_be_asked_about(world: World) -> None:
    world.tour = await make_tour(
        world.session, world.provider, price_per_person=None, duration_days=None
    )
    assert (await world.ask()).json()["items"] == []


async def test_the_highest_price_can_still_get_suggestions(world: World) -> None:
    """The database has room for 99,999,999.99 and not a cent more."""
    world.tour.price_per_person = Decimal("99999990.00")
    await world.session.flush()
    assert await world.reason() in ("limit", "too_small")
    world.tour.price_per_person = Decimal("95000000.00")
    await world.session.flush()
    assert (await world.suggestion())["suggested_price"] == "99999990.00"


async def test_no_answer_names_another_provider(world: World) -> None:
    others = await world.others(150, 150, 150, 150, 150)
    for tour in others:
        await book(world.session, tour, await make_tour_date(world.session, tour), 2)
    r = await world.ask()
    assert "Similar tours cost about $150." in r.text
    bookings = await world.session.scalars(select(Booking).where(Booking.tour_id != world.tour.id))
    secret = [str(b.id) for b in bookings] + ["Secret Rival", "Hidden Gem"]
    secret += [str(x) for t in others for x in (t.id, t.provider_id, t.slug)]
    saved = (await world.session.scalars(select(PriceSuggestion))).one()
    for shown in (r.text, str(saved.facts), str(saved.reasons)):
        assert not [s for s in secret if s in shown]


async def test_the_admins_switch(world: World) -> None:
    found = await world.suggestion()
    await world.session.merge(PlatformSetting(key="price_suggestions", value=False))
    await world.session.flush()
    body = (await world.ask()).json()
    assert (body["enabled"], body["items"]) == (False, [])
    assert await world.answer("use", found["id"]) == OUTDATED
    assert await world.price() is None


async def test_another_providers_suggestion_is_404(world: World) -> None:
    found = await world.suggestion()
    other = await make_provider(world.session)
    assert (await world.ask(other)).status_code == 404
    for what in ("dismiss", "use"):
        assert await world.answer(what, found["id"], other) == (404, "NOT_FOUND")
    r = await world.client.put(
        f"{API}/tours/{world.tour.id}/lowest-price",
        headers=auth_headers(other),
        json={"lowest_price": 5},
    )
    assert r.status_code == 404
    assert await world.saved() == [(S.open, 130)]


async def test_a_suspended_provider_gets_403(world: World) -> None:
    found = await world.suggestion()
    assert world.provider.provider_profile is not None
    world.provider.provider_profile.approval_status = ApprovalStatus.suspended
    await world.session.flush()
    assert (await world.ask()).status_code == 403
    for what in ("dismiss", "use"):
        assert await world.answer(what, found["id"]) == (403, "PROVIDER_SUSPENDED")
    assert await world.price() is None


# --- the lowest price ----------------------------------------------------------------


async def test_suggestions_stay_above_the_lowest_price(world: World) -> None:
    empty = await world.add_date(10)

    async def lowest(price: Any) -> int:
        r = await world.client.put(
            f"{API}/tours/{world.tour.id}/lowest-price",
            headers=auth_headers(world.provider),
            json={"lowest_price": price},
        )
        return r.status_code

    assert (await world.suggestion(empty))["suggested_price"] == "110.00"
    assert await lowest("115") == 204
    assert (await world.suggestion(empty))["suggested_price"] == "115.00"
    assert await lowest("120.00") == 204
    assert await world.reason(empty) == "limit"
    assert (await world.ask()).json()["lowest_price"] == "120.00"
    assert await lowest(None) == 204
    assert (await world.ask()).json()["lowest_price"] is None
    assert (await world.session.scalars(select(PriceLowest))).all() == []
    for wrong in (0, -1, "10.999", "abc", "NaN"):
        assert await lowest(wrong) == 422
    public = await world.client.get(f"/api/v1/tours/{world.tour.id}")
    assert "lowest_price" not in public.text


# --- saying no -----------------------------------------------------------------------


async def test_a_dismissed_direction_waits_14_days(world: World) -> None:
    found = await world.suggestion()
    assert await world.answer("dismiss", found["id"], reason="too_high") == (204, None)
    saved = await world.session.get_one(PriceSuggestion, found["id"], populate_existing=True)
    assert (saved.status, saved.dismiss_reason) == (S.dismissed, "too_high")
    assert saved.answered_at is not None
    assert await world.reason() == "dismissed_recently"

    await world.change(found["id"], answered_at=utc_now() - 14 * DAY + timedelta(minutes=1))
    assert await world.reason() == "dismissed_recently"
    await world.change(found["id"], answered_at=utc_now() - 14 * DAY)
    assert (await world.suggestion())["suggested_price"] == "130.00"


async def test_the_other_direction_is_not_held_back(world: World) -> None:
    found = await world.suggestion()
    await world.answer("dismiss", found["id"])
    await world.others(60, 60, 60, 60, 60)
    await world.session.execute(update(Booking).values(status=BookingStatus.pending))
    cut = await world.suggestion()
    assert (cut["suggested_price"], cut["evidence"]) == ("115.00", "limited")


async def test_another_date_is_not_held_back(world: World) -> None:
    found = await world.suggestion()
    await world.answer("dismiss", found["id"])
    date = await world.add_date(23)
    await book(world.session, world.tour, date, 8, 8)
    assert (await world.suggestion(date))["suggested_price"] == "130.00"


async def test_dismissing_twice_or_too_late(world: World) -> None:
    found = await world.suggestion()
    assert await world.answer("dismiss", found["id"], reason="wrong_time") == (204, None)
    assert await world.answer("dismiss", found["id"], reason="other") == (204, None)
    reason = await world.session.scalar(select(PriceSuggestion.dismiss_reason))
    assert reason == "wrong_time"
    assert await world.answer("dismiss", found["id"], reason="because") == (422, "VALIDATION_ERROR")
    late = {"status": S.open, "answered_at": None, "dismiss_reason": None}
    await world.change(found["id"], **late, expires_at=utc_now())
    assert await world.answer("dismiss", found["id"]) == OUTDATED
    for status in (S.used, S.expired):
        answered = utc_now() if status is S.used else None
        await world.change(found["id"], status=status, answered_at=answered)
        assert await world.answer("dismiss", found["id"]) == OUTDATED


# --- using one -----------------------------------------------------------------------


async def test_using_one_changes_the_price_of_its_date(world: World) -> None:
    other = await world.add_date(50)
    found = await world.suggestion()
    r = await world.client.post(
        f"{API}/price-suggestions/{found['id']}/use", headers=auth_headers(world.provider)
    )
    assert r.status_code == 200, r.text
    assert (r.json()["id"], r.json()["price_per_person"]) == (str(world.date.id), "130.00")
    (change,) = await world.session.scalars(select(PriceChange))
    assert (change.tour_date_id, change.old_price, change.new_price) == (world.date.id, None, 130)
    assert (str(change.suggestion_id), change.actor_id) == (found["id"], world.provider.id)
    saved = await world.session.get_one(PriceSuggestion, found["id"], populate_existing=True)
    assert saved.status == S.used and saved.answered_at is not None
    events = await world.session.scalars(select(AuditEvent.action))
    assert events.all() == ["tour_date.price_changed"]
    # The other date still costs 120. Once it is closed, the lowest price is the new one.
    assert (await world.client.get(f"/api/v1/tours/{world.tour.id}")).json()[
        "from_price"
    ] == "120.00"
    await world.session.delete(other)
    await world.session.flush()
    assert await world.reason() == "changed_recently"


async def test_the_from_price_follows(world: World) -> None:
    found = await world.suggestion()
    assert await world.answer("use", found["id"]) == (200, None)
    r = await world.client.get(f"/api/v1/tours/{world.tour.id}")
    assert r.json()["from_price"] == "130.00"


async def test_a_second_press_gets_409(world: World) -> None:
    found = await world.suggestion()
    assert await world.answer("use", found["id"]) == (200, None)
    assert await world.answer("use", found["id"]) == OUTDATED
    assert await world.session.scalar(select(func.count()).select_from(PriceChange)) == 1


@pytest.mark.parametrize(
    "what",
    [
        "price",
        "sold_out",
        "48_hours",
        "3_days",
        "closed",
        "offline",
        "dismissed",
        "lowest_price",
        "similar",
    ],
)
async def test_an_outdated_one_changes_nothing(world: World, what: str) -> None:
    s, tour, date = world.session, world.tour, world.date
    if what == "3_days":
        date = await world.add_date(4)
        world.date = date
    if what == "similar":
        await world.others(150, 150, 150, 150, 150)
    found = await world.suggestion(date)
    if what == "price":
        date.price_per_person = Decimal(125)
    elif what == "sold_out":
        await book(s, tour, date, 5)
    elif what == "48_hours":
        await world.change(found["id"], expires_at=utc_now())
    elif what == "3_days":
        date.starts_at = utc_now() + 3 * DAY - timedelta(minutes=1)
        date.ends_at = date.starts_at + DAY
    elif what == "closed":
        date.status = TourDateStatus.closed
    elif what == "offline":
        tour.status = TourStatus.unpublished
    elif what == "dismissed":
        await world.answer("dismiss", found["id"])
    elif what == "lowest_price":
        s.add(PriceLowest(tour_id=tour.id, lowest_price=Decimal(200)))
    elif what == "similar":
        (one, *_) = await s.scalars(select(Tour).where(Tour.id != tour.id))
        one.status = TourStatus.unpublished
    await s.flush()
    before = await world.price()
    assert await world.answer("use", found["id"]) == OUTDATED
    assert await world.price() == before
    assert (await s.scalars(select(PriceChange))).all() == []


async def test_a_day_later_the_same_price_can_still_be_used(world: World) -> None:
    found = await world.suggestion()
    world.date.starts_at -= DAY
    await world.session.flush()
    assert await world.answer("use", found["id"]) == (200, None)


# --- at the same moment --------------------------------------------------------------


async def _live(sessions: Sessions) -> tuple[User, Tour, TourDate]:
    async with sessions() as s:
        provider = await make_provider(s)
        tour = await make_tour(
            s, provider, status=TourStatus.published, price_per_person=Decimal(120)
        )
        date = await make_tour_date(s, tour, days_from_now=22, capacity=20)
        await book(s, tour, date, 8, 8)
        await s.commit()
    return provider, tour, date


async def _ask(sessions: Sessions, provider: User, tour: Tour) -> str | None:
    async with sessions() as s:
        (item,) = (await PricingService(s).suggest(provider, tour.id)).items
        return str(item.suggestion.id) if item.suggestion else None


async def _ask_all(sessions: Sessions, provider: User, tour: Tour) -> int:
    async with sessions() as s:
        return len((await PricingService(s).suggest(provider, tour.id)).items)


async def _use(sessions: Sessions, provider: User, id: Any) -> str:
    async with sessions() as s:
        try:
            await PricingService(s).use(provider, id)
        except AppError as exc:
            return exc.code
        return "used"


async def test_two_tabs_at_once_save_one(sessions: Sessions) -> None:
    provider, tour, _ = await _live(sessions)
    found = await asyncio.gather(*(_ask(sessions, provider, tour) for _ in range(6)))
    assert len(set(found)) == 1 and found[0] is not None
    async with sessions() as s:
        assert await s.scalar(select(func.count()).select_from(PriceSuggestion)) == 1


async def test_two_presses_at_once_leave_one_change(sessions: Sessions) -> None:
    provider, tour, date = await _live(sessions)
    id = await _ask(sessions, provider, tour)
    results = await asyncio.gather(*(_use(sessions, provider, id) for _ in range(4)))
    assert sorted(results) == ["SUGGESTION_OUTDATED"] * 3 + ["used"]
    async with sessions() as s:
        assert await s.scalar(select(func.count()).select_from(PriceChange)) == 1
        assert (await s.get_one(TourDate, date.id)).price_per_person == 130


async def test_listing_using_and_the_scheduled_run_at_once_all_finish(sessions: Sessions) -> None:
    provider, tour, date = await _live(sessions)
    for _ in range(5):
        id = await _ask(sessions, provider, tour)
        used, *_ = await asyncio.gather(
            _use(sessions, provider, id),
            _ask(sessions, provider, tour),
            clean_up_suggestions(sessions, utc_now() + 3 * DAY),
            _ask(sessions, provider, tour),
        )
        assert used in ("used", "SUGGESTION_OUTDATED")
        async with sessions() as s:  # as before, for the next round
            await s.execute(update(TourDate).values(price_per_person=None))
            for row in await s.scalars(select(PriceChange)):
                await s.delete(row)
            await s.commit()


async def test_asking_never_stops_a_suspension(sessions: Sessions) -> None:
    provider, tour, _ = await _live(sessions)
    assert provider.provider_profile is not None
    async with sessions() as s:
        # What a suspension does first: it holds the provider, and then takes their tours.
        await s.execute(
            select(ProviderProfile.id)
            .where(ProviderProfile.id == provider.provider_profile.id)
            .with_for_update()
        )
        asking = asyncio.create_task(_ask_all(sessions, provider, tour))
        waiting = text(
            "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'"
            " AND datname = current_database()"
        )
        async with asyncio.timeout(10):
            while not await s.scalar(waiting):
                await asyncio.sleep(0.02)
                await s.execute(text("SELECT pg_stat_clear_snapshot()"))
        await s.execute(
            update(Tour).where(Tour.id == tour.id).values(status=TourStatus.unpublished)
        )
        await s.commit()
    assert await asking == 0


# --- the scheduled run ---------------------------------------------------------------


async def test_the_scheduled_run_ends_and_deletes(sessions: Sessions) -> None:
    provider, tour, _ = await _live(sessions)
    id = await _ask(sessions, provider, tour)
    now = utc_now()
    assert await clean_up_suggestions(sessions, now) == 0
    assert await _use(sessions, provider, id) == "used"
    async with sessions() as s:
        await s.execute(
            update(PriceSuggestion).values(status=S.open, answered_at=None, expires_at=now)
        )
        await s.commit()
    async with sessions() as holder:
        await holder.scalars(select(PriceSuggestion).with_for_update())
        assert await clean_up_suggestions(sessions, now) == 0  # somebody holds it
    assert await clean_up_suggestions(sessions, now) == 1
    async with sessions() as s:
        assert (await s.scalars(select(PriceSuggestion.status))).all() == [S.expired]
        await s.execute(update(PriceSuggestion).values(created_at=now - KEEP - DAY))
        await s.commit()
    assert await clean_up_suggestions(sessions, now) == 1
    async with sessions() as s:
        assert (await s.scalars(select(PriceSuggestion))).all() == []
        # The price change stays, without the suggestion it came from.
        assert (await s.scalars(select(PriceChange.suggestion_id))).all() == [None]


async def test_the_database_keeps_one_open_suggestion_per_date(world: World) -> None:
    found = await world.suggestion()
    saved = await world.session.get_one(PriceSuggestion, found["id"])
    columns = PriceSuggestion.__table__.columns.keys()
    twin = {name: getattr(saved, name) for name in columns if name != "id"}
    world.session.add(PriceSuggestion(**twin))
    with pytest.raises(IntegrityError, match="uq_price_suggestions_open"):
        await world.session.flush()
