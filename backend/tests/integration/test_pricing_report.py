"""What the admin report says about price suggestions and the bookings around their answers."""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.modules.bookings.models import BookingStatus
from app.modules.pricing.models import PriceSuggestion, SuggestionStatus
from app.modules.pricing.report import MIN_RESULTS
from app.modules.tours.models import Tour, TourDate, TourStatus
from app.modules.users.models import User, UserRole
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.helpers import auth_headers

URL = "/api/v1/admin/pricing/report"
DAY = timedelta(days=1)
SECOND = timedelta(seconds=1)
S = SuggestionStatus


class World:
    def __init__(self, client: AsyncClient, session: AsyncSession) -> None:
        self.client, self.session, self.now = client, session, utc_now()

    provider: User
    admin: User
    traveler: User

    async def setup(self) -> None:
        self.provider = await make_provider(self.session)
        self.admin = await make_user(self.session, role=UserRole.admin)
        self.traveler = await make_user(self.session)

    async def date(self, starts_in: int = 60, made: int = 100, **fields: Any) -> TourDate:
        """A date `starts_in` days from now. A tour has one date a day, so each has its own tour."""
        tour = await make_tour(
            self.session, self.provider, status=TourStatus.published, with_image=False
        )
        return await make_tour_date(
            self.session, tour, days_from_now=starts_in, created_at=self.now - made * DAY, **fields
        )

    async def suggest(
        self,
        date: TourDate,
        status: SuggestionStatus = S.used,
        *,
        answered: float = 20,  # days ago
        price: int = 55,
        codes: tuple[str, ...] = ("filling_fast",),
        **fields: Any,
    ) -> PriceSuggestion:
        assert self.provider.provider_profile is not None
        at = self.now - answered * DAY
        values: dict[str, Any] = {
            "current_price": Decimal(50),
            "currency": "USD",
            "evidence": "limited",
            "facts": {"lowest_price": "41.23"},
            "engine_version": "0",
            "policy_version": "0",
            "created_at": at,
            "answered_at": at if status in (S.used, S.dismissed) else None,
            "expires_at": at + timedelta(hours=48),
        } | fields
        found = PriceSuggestion(
            tour_id=date.tour_id,
            tour_date_id=date.id,
            provider_id=self.provider.provider_profile.id,
            suggested_price=Decimal(price),
            reasons=[{"code": c, "percent": "5", "message": "m"} for c in codes],
            status=status,
            **values,
        )
        self.session.add(found)
        await self.session.flush()
        return found

    async def book(
        self,
        date: TourDate,
        at: datetime,
        status: BookingStatus = BookingStatus.accepted,
        travelers: int = 1,
    ) -> None:
        tour = await self.session.get_one(Tour, date.tour_id)
        await make_booking(
            self.session,
            self.traveler,
            tour,
            date,
            status=status,
            travelers=travelers,
            created_at=at,
        )

    async def report(self, **params: int) -> dict[str, Any]:
        r = await self.client.get(URL, headers=auth_headers(self.admin), params=params)
        assert r.status_code == 200, r.text
        assert "41.23" not in r.text  # the provider's lowest price is their secret
        return dict(r.json())

    async def result(self, answer: str = "used", direction: str = "raise") -> dict[str, Any]:
        rows = (await self.report())["results"]
        (found,) = [r for r in rows if (r["answer"], r["direction"]) == (answer, direction)]
        return dict(found)


@pytest.fixture
async def world(client: AsyncClient, db_session: AsyncSession) -> World:
    world = World(client, db_session)
    await world.setup()
    return world


async def test_an_empty_database_gives_zeros(world: World) -> None:
    report = await world.report()
    assert report == {
        "days": 90,
        "min_results": 20,
        "counts": {"open": 0, "used": 0, "dismissed": 0, "expired": 0},
        "dismiss_reasons": [],
        "reasons": [],
        "results": [
            {
                "answer": answer,
                "direction": direction,
                "suggestions": 0,
                "bookings_per_day_before": None,
                "bookings_per_day_after": None,
                "past_dates": 0,
                "share_sold": None,
            }
            for answer in ("used", "dismissed")
            for direction in ("raise", "cut")
        ],
    }


async def test_counts_answers_and_reasons(world: World) -> None:
    both = ("filling_fast", "below_similar")
    await world.suggest(await world.date(), S.used, codes=both)
    await world.suggest(await world.date(), S.used)
    await world.suggest(await world.date(), S.dismissed, codes=both, dismiss_reason="too_high")
    await world.suggest(await world.date(), S.dismissed, dismiss_reason="too_high")
    await world.suggest(await world.date(), S.dismissed)
    await world.suggest(await world.date(), S.expired, price=45, codes=("many_left",))
    await world.suggest(await world.date(), S.open, answered=1)
    report = await world.report()
    assert report["counts"] == {"open": 1, "used": 2, "dismissed": 3, "expired": 1}
    assert report["dismiss_reasons"] == [
        {"reason": "too_high", "suggestions": 2},
        {"reason": None, "suggestions": 1},
    ]
    assert report["reasons"] == [
        {"code": "filling_fast", "open": 1, "used": 2, "dismissed": 3, "expired": 0},
        {"code": "below_similar", "open": 0, "used": 1, "dismissed": 1, "expired": 0},
        {"code": "many_left", "open": 0, "used": 0, "dismissed": 0, "expired": 1},
    ]


async def test_one_that_ended_isnt_open_before_the_scheduled_run_either(world: World) -> None:
    await world.suggest(await world.date(), S.open, answered=3)
    report = await world.report()
    assert report["counts"] == {"open": 0, "used": 0, "dismissed": 0, "expired": 1}
    assert (report["reasons"][0]["open"], report["reasons"][0]["expired"]) == (0, 1)


async def test_only_suggestions_of_the_period_count(world: World) -> None:
    await world.suggest(await world.date(), answered=29)
    await world.suggest(await world.date(), answered=31)
    assert (await world.report(days=30))["counts"]["used"] == 1
    assert (await world.report(days=32))["counts"]["used"] == 2


async def test_both_edges_of_both_windows(world: World) -> None:
    for _ in range(MIN_RESULTS):
        date = await world.date(capacity=10)
        at = (await world.suggest(date, answered=20)).answered_at
        assert at is not None
        await world.book(date, at - 14 * DAY - SECOND)  # too early
        await world.book(date, at - 14 * DAY)
        await world.book(date, at - SECOND)
        await world.book(date, at)
        await world.book(date, at + SECOND)
        await world.book(date, at + 14 * DAY - SECOND)
        await world.book(date, at + 14 * DAY)  # too late
    found = await world.result()
    assert found["suggestions"] == 20
    assert found["bookings_per_day_before"] == pytest.approx(2 / 14, abs=0.001)
    assert found["bookings_per_day_after"] == pytest.approx(3 / 14, abs=0.001)


async def test_a_younger_date_and_an_early_start_make_the_windows_shorter(world: World) -> None:
    for _ in range(MIN_RESULTS):
        date = await world.date(starts_in=0, made=25)
        answered = date.starts_at - 4 * DAY  # so 4 days after it, the tour starts
        await world.suggest(date, answered_at=answered, created_at=answered)
        date.created_at = answered - 5 * DAY
        await world.book(date, answered - DAY)
        await world.book(date, answered + DAY)
    found = await world.result()
    assert found["bookings_per_day_before"] == pytest.approx(1 / 5, abs=0.001)
    assert found["bookings_per_day_after"] == pytest.approx(1 / 4, abs=0.001)


async def test_a_window_that_isnt_over_is_left_out_on_both_sides(world: World) -> None:
    for _ in range(MIN_RESULTS):
        await world.suggest(await world.date(), answered=15)
    date = await world.date()
    await world.suggest(date, answered=13)
    for days in (14, 12, 1):
        await world.book(date, world.now - days * DAY)
    found = await world.result()
    assert found["suggestions"] == 20
    assert (found["bookings_per_day_before"], found["bookings_per_day_after"]) == (0, 0)


async def test_19_are_too_few_and_20_are_enough(world: World) -> None:
    for _ in range(MIN_RESULTS - 1):
        await world.suggest(await world.date(starts_in=-1), S.dismissed, price=45)
    found = await world.result("dismissed", "cut")
    assert (found["suggestions"], found["past_dates"]) == (19, 19)
    assert found["bookings_per_day_before"] is found["bookings_per_day_after"] is None
    assert found["share_sold"] is None
    await world.suggest(await world.date(starts_in=-1), S.dismissed, price=45)
    found = await world.result("dismissed", "cut")
    assert (found["suggestions"], found["past_dates"]) == (20, 20)
    assert (found["bookings_per_day_before"], found["share_sold"]) == (0, 0)
    assert (await world.result("dismissed", "raise"))["suggestions"] == 0
    assert (await world.result("used", "cut"))["suggestions"] == 0


@pytest.mark.parametrize("later", [timedelta(0), SECOND])  # the database's clock can be ahead
async def test_dates_made_at_the_moment_of_the_answer_have_no_days_before(
    world: World, later: timedelta
) -> None:
    for _ in range(MIN_RESULTS):
        date = await world.date()
        date.created_at = world.now - 20 * DAY + later
        await world.suggest(date, answered=20)
    found = await world.result()
    assert (found["bookings_per_day_before"], found["bookings_per_day_after"]) == (None, 0)


async def test_a_date_moved_to_before_the_answer_has_no_window(world: World) -> None:
    await world.suggest(await world.date(starts_in=-30), answered=20)
    assert (await world.result())["suggestions"] == 0


async def test_only_bookings_the_provider_accepted_count(world: World) -> None:
    for _ in range(MIN_RESULTS):
        date = await world.date(starts_in=-1, capacity=20)
        await world.suggest(date, answered=20)
        for status in BookingStatus:
            await world.book(date, world.now - 21 * DAY, status, travelers=2)
    found = await world.result()
    # accepted, completed and no-show: the places were sold
    assert found["bookings_per_day_before"] == pytest.approx(3 / 14, abs=0.001)
    assert found["share_sold"] == pytest.approx(6 / 20)


async def test_a_date_with_two_answers_is_one_past_date(world: World) -> None:
    dates = [await world.date(starts_in=-1) for _ in range(MIN_RESULTS)]
    for date in dates:
        await world.suggest(date, answered=40)
        await world.suggest(date, answered=20)
    await world.book(dates[0], world.now - 21 * DAY, travelers=10)
    found = await world.result()
    assert (found["suggestions"], found["past_dates"]) == (40, 20)
    assert found["share_sold"] == pytest.approx(10 / 200)


async def test_a_date_that_is_still_to_come_isnt_a_past_date(world: World) -> None:
    await world.suggest(await world.date(starts_in=1))
    found = await world.result()
    assert (found["suggestions"], found["past_dates"]) == (1, 0)


async def test_averages_are_all_bookings_over_all_days(world: World) -> None:
    for n in range(MIN_RESULTS):
        new = n < 10  # half of them: one day before, one booking in it, sold to 10 of 10
        date = await world.date(starts_in=-1, made=21 if new else 100, capacity=10 if new else 30)
        at = (await world.suggest(date, answered=20)).answered_at
        assert at is not None
        if new:
            await world.book(date, at - DAY / 2, travelers=10)
            await world.book(date, at + DAY, BookingStatus.cancelled)
    found = await world.result()
    # 10 bookings in 10 * 1 + 10 * 14 days, not the middle of 1 a day and 0 a day
    assert found["bookings_per_day_before"] == pytest.approx(10 / 150, abs=0.001)
    assert found["share_sold"] == pytest.approx(100 / 400)


async def test_averages_after_are_over_all_days_too(world: World) -> None:
    for n in range(MIN_RESULTS):
        soon = n < 10  # half of them start four days after the answer
        date = await world.date(starts_in=-10 if soon else 60)
        answered = date.starts_at - 4 * DAY if soon else world.now - 20 * DAY
        await world.suggest(date, answered_at=answered, created_at=answered)
        if soon:
            await world.book(date, answered + DAY)
    assert (await world.result())["bookings_per_day_after"] == pytest.approx(10 / 180, abs=0.001)


async def test_nothing_in_the_report_is_older_than_the_period(world: World) -> None:
    old = await world.date(starts_in=-1)
    await world.suggest(old, S.dismissed, answered=91, dismiss_reason="too_high")
    report = await world.report()
    assert (report["dismiss_reasons"], report["reasons"]) == ([], [])
    assert {(r["suggestions"], r["past_dates"]) for r in report["results"]} == {(0, 0)}


async def test_enough_suggestions_can_be_about_too_few_dates(world: World) -> None:
    dates = [await world.date(starts_in=-1) for _ in range(MIN_RESULTS - 1)]
    for date in [*dates, dates[0]]:
        await world.suggest(date)
    found = await world.result()
    assert (found["suggestions"], found["past_dates"]) == (20, 19)
    assert (found["bookings_per_day_after"], found["share_sold"]) == (0, None)


@pytest.mark.parametrize("days", [0, 367])
async def test_the_period_has_limits(world: World, days: int) -> None:
    r = await world.client.get(URL, headers=auth_headers(world.admin), params={"days": days})
    assert r.status_code == 422


async def test_providers_may_not_see_it(world: World) -> None:
    r = await world.client.get(URL, headers=auth_headers(world.provider))
    assert (r.status_code, r.json()["error"]["code"]) == (403, "FORBIDDEN")
