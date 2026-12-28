"""A whole search: what the AI is asked, what happens without it, and what comes out."""

import asyncio
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
import structlog
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.integrations.search import TourSource
from app.models_registry import SEARCH_TABLES
from app.modules.catalog.models import Destination
from app.modules.tours.models import Tour
from app.search import service
from app.search.answers import Answers
from app.search.budget import Budget
from app.search.ports import AIBudgetSpent, AINotAsked, AIUnavailable
from app.search.service import AI, Search, SearchConfig
from app.search.types import Filter
from app.search_config import (
    DAY_LIMIT_NEURONS,
    EMBEDDERS,
    FILTERS,
    IGNORED_WORDS,
    READER,
    SEARCH_LIMIT_NEURONS,
)
from tests.integration.test_search_lists import add, direction

Sessions = async_sessionmaker[AsyncSession]
NOW = datetime(2027, 1, 10, 12, tzinfo=UTC)
EXAMPLE = "A family-friendly desert tour under $200 with hotel pickup"
EXAMPLE_READ = {
    "max_price": 200, "features": ["hotel_pickup", "family_friendly"], "words": "desert"
}  # fmt: skip


class FakeAI:
    """Both models. Each can fail, hang or be watched."""

    def __init__(self, engine: AsyncEngine | None = None) -> None:
        self.engine = engine
        self.says: dict[str, Any] = {}
        self.points: tuple[float, ...] = (1.0, 0.0)
        self.read_error: Exception | None = None
        self.embed_error: Exception | None = None
        self.seconds = 0.0
        self.together: asyncio.Barrier | None = None  # neither answers before both are asked
        # What the calls for the meaning do, in their order: wait for an event, raise, or answer.
        self.embed_calls: list[asyncio.Event | Exception | None] = []
        self.asked_twice = asyncio.Event()
        self.gave_up = 0
        self.read: list[str] = []
        self.embedded: list[str] = []
        self.asked = asyncio.Event()

    async def _answer(self, error: Exception | None) -> None:
        if self.engine is not None:  # no connection waits for the AI
            assert self.engine.pool.checkedout() == 0  # type: ignore[attr-defined]
        self.asked.set()
        await asyncio.sleep(self.seconds)
        if self.together is not None:
            async with asyncio.timeout(10):
                await self.together.wait()
        if error is not None:
            raise error

    def ports(self) -> AI:
        fake = self

        class Reader:
            model = READER

            async def read(
                self, sentence: str, filters: Sequence[Filter], today: date
            ) -> dict[str, Any]:
                fake.read.append(sentence)
                await fake._answer(fake.read_error)
                return fake.says

            def neurons(self, sentence: str, filters: Sequence[Filter], today: date) -> float:
                return 9.0

        class Embedder:
            model = EMBEDDERS[0]
            dimensions = 768

            async def embed(self, texts: Sequence[str], *, query: bool) -> list[list[float]]:
                assert query
                fake.embedded += texts
                if len(fake.embedded) == 2:
                    fake.asked_twice.set()
                call = fake.embed_calls.pop(0) if fake.embed_calls else None
                if isinstance(call, Exception):
                    raise call
                if call is not None:
                    try:
                        await call.wait()
                    except asyncio.CancelledError:
                        fake.gave_up += 1
                        raise
                await fake._answer(fake.embed_error)
                return [direction(*fake.points) for _ in texts]

        return AI(Reader(), Embedder())


class Setup:
    def __init__(self, sessions: Sessions, engine: AsyncEngine) -> None:
        self.sessions = sessions
        self.ai = FakeAI(engine)
        self.budget = Budget(
            sessions, SEARCH_TABLES, SEARCH_LIMIT_NEURONS, DAY_LIMIT_NEURONS, lambda: NOW
        )
        self.search = self.with_ai(self.ai.ports())

    def with_ai(self, ai: AI | None, again: float | None = None, within: float = 10) -> Search:
        return Search(
            self.sessions,
            TourSource(),
            SEARCH_TABLES,
            SearchConfig(FILTERS, EMBEDDERS[0], 0.6, IGNORED_WORDS, again, within),
            Answers(self.sessions, SEARCH_TABLES, (READER, EMBEDDERS[0]), "1"),
            self.budget,
            ai,
            lambda: NOW,
        )

    async def add(self, *args: Any, **fields: Any) -> str:
        async with self.sessions() as s:
            tour: Tour = await add(s, *args, **fields)
            await s.commit()
            return str(tour.id)

    async def rows(self, table: Any) -> list[Any]:
        async with self.sessions() as s:
            return list((await s.execute(select(table))).all())

    async def example(self) -> list[str]:
        """The right tours for EXAMPLE in their order, among others."""
        both = {"family_friendly": True, "hotel_pickup": True}
        cheap = {"price_per_person": Decimal(150)}
        camp = await self.add("Desert camp", (1, 0), both, **cheap)
        drive = await self.add("Desert drive", (1, 0), {"hotel_pickup": True}, **cheap)
        silent = await self.add("Desert walk", (1, 0), **cheap)
        await self.add("Desert palace", (1, 0), both, price_per_person=Decimal(250))
        await self.add("Desert race", (1, 0), {"family_friendly": False}, **cheap)
        await self.add("Museum", (0, 1), both, **cheap)
        return [camp, drive, silent]


@pytest.fixture
def logs(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """What the search logs. `capture_logs` misses it once an earlier test has used that logger."""
    capture = structlog.testing.LogCapture()
    logger = structlog.wrap_logger(structlog.PrintLogger(), processors=[capture])
    monkeypatch.setattr(service, "log", logger)
    return capture.entries


@pytest.fixture
def setup(sessions: Sessions, engine: AsyncEngine) -> Setup:
    return Setup(sessions, engine)


async def test_the_example(setup: Setup) -> None:
    right = await setup.example()
    setup.ai.says = EXAMPLE_READ
    found = await setup.search.sentence(EXAMPLE)
    assert found.ids == right
    assert (found.mode, found.closest_only) == ("full", False)
    assert found.reading.filters == {k: v for k, v in EXAMPLE_READ.items() if k != "words"}
    assert found.reading.words == "desert"
    assert setup.ai.read == setup.ai.embedded == [EXAMPLE]


async def test_the_same_sentence_asks_the_ai_once(setup: Setup) -> None:
    right = await setup.example()
    setup.ai.says = EXAMPLE_READ
    for sentence in (EXAMPLE, EXAMPLE, f" {EXAMPLE.upper()} "):
        found = await setup.search.sentence(sentence)
        assert (found.ids, found.mode) == (right, "full")
    assert len(setup.ai.read) == len(setup.ai.embedded) == 1
    (saved,) = await setup.rows(SEARCH_TABLES.answers)
    assert (saved.hits, saved.results) == (3, 3)
    (usage,) = await setup.rows(SEARCH_TABLES.usage)
    assert (usage.searches, usage.without_ai, usage.found_nothing) == (3, 0, 0)
    assert Decimal(9) < usage.neurons < Decimal("9.1")


# --- when something goes wrong --------------------------------------------------------------


@pytest.mark.parametrize("error", [AIUnavailable("down"), RuntimeError(EXAMPLE)])
async def test_the_reading_model_fails(setup: Setup, logs: list[Any], error: Exception) -> None:
    right = await setup.example()
    setup.ai.read_error = error
    found = await setup.search.sentence(EXAMPLE)
    assert (found.ids, found.mode) == (right, "no_reading")
    assert found.reading.filters == {k: v for k, v in EXAMPLE_READ.items() if k != "words"}
    assert [e["event"] for e in logs] in (["search_ai_failed"], ["search_ai_broke"])
    assert "desert" not in str(logs).lower()
    # The next visitor gets the AI's reading, not the rules'.
    setup.ai.read_error, setup.ai.says = None, EXAMPLE_READ
    assert (await setup.search.sentence(EXAMPLE)).mode == "full"
    assert (len(setup.ai.read), len(setup.ai.embedded)) == (2, 1)


async def test_the_meaning_model_fails(setup: Setup) -> None:
    right = await setup.example()
    setup.ai.says, setup.ai.embed_error = EXAMPLE_READ, AIUnavailable("down")
    found = await setup.search.sentence(EXAMPLE)
    assert (found.ids, found.mode) == (right, "words_only")
    setup.ai.embed_error = None
    assert (await setup.search.sentence(EXAMPLE)).mode == "full"
    assert (len(setup.ai.read), len(setup.ai.embedded)) == (1, 2)


async def test_both_models_fail(setup: Setup) -> None:
    right = await setup.example()
    setup.ai.read_error = setup.ai.embed_error = AIUnavailable("down")
    found = await setup.search.sentence(EXAMPLE)
    assert (found.ids, found.mode) == (right, "words_only")
    assert await setup.rows(SEARCH_TABLES.answers) == []
    (usage,) = await setup.rows(SEARCH_TABLES.usage)
    assert (usage.searches, usage.without_ai) == (1, 1)


async def test_the_models_are_asked_at_the_same_time(setup: Setup) -> None:
    setup.ai.says, setup.ai.together = EXAMPLE_READ, asyncio.Barrier(2)
    assert (await setup.search.sentence(EXAMPLE)).mode == "full"


async def neurons(setup: Setup) -> Decimal:
    (usage,) = await setup.rows(SEARCH_TABLES.usage)
    used: Decimal = usage.neurons
    return used


async def test_a_slow_call_for_the_meaning_is_made_again(setup: Setup) -> None:
    right = await setup.example()
    setup.ai.says, setup.ai.embed_calls = EXAMPLE_READ, [asyncio.Event()]
    async with asyncio.timeout(10):
        found = await setup.with_ai(setup.ai.ports(), again=0.01).sentence(EXAMPLE)
    assert (found.ids, found.mode) == (right, "full")
    assert (len(setup.ai.read), len(setup.ai.embedded), setup.ai.gave_up) == (1, 2, 1)
    assert await neurons(setup) > Decimal(9) + Decimal("0.01")  # both calls are counted


async def test_the_first_call_can_still_win(setup: Setup) -> None:
    first = asyncio.Event()
    setup.ai.embed_calls = [first, asyncio.Event()]
    search = setup.with_ai(setup.ai.ports(), again=0.01)
    found = asyncio.create_task(search.sentence("desert camp"))
    async with asyncio.timeout(10):
        await setup.ai.asked_twice.wait()
    first.set()
    assert ((await found).mode, setup.ai.gave_up) == ("full", 1)


async def test_a_quick_answer_or_refusal_is_not_asked_again(setup: Setup) -> None:
    search = setup.with_ai(setup.ai.ports(), again=5)
    assert (await search.sentence("desert camp")).mode == "full"
    setup.ai.embed_calls = [AIUnavailable("HTTP 500")]
    assert (await search.sentence("desert walk")).mode == "words_only"
    assert len(setup.ai.embedded) == 2


@pytest.mark.parametrize("second", [AIUnavailable("HTTP 500"), AINotAsked("open")])
async def test_the_first_call_goes_on_when_the_second_fails(
    setup: Setup, monkeypatch: pytest.MonkeyPatch, second: Exception
) -> None:
    first, given_back, give_back = asyncio.Event(), asyncio.Event(), setup.budget.give_back

    async def watched(neurons: float) -> None:
        await give_back(neurons)
        given_back.set()

    monkeypatch.setattr(setup.budget, "give_back", watched)
    setup.ai.embed_calls = [first, second]
    search = setup.with_ai(setup.ai.ports(), again=0.01)
    found = asyncio.create_task(search.sentence("desert camp"))
    not_made = isinstance(second, AINotAsked)
    async with asyncio.timeout(10):
        await (given_back if not_made else setup.ai.asked_twice).wait()
    first.set()
    assert (await found).mode == "full"
    assert await neurons(setup) == Decimal("0.01" if not_made else "0.02")


async def test_both_calls_together_have_one_time_limit(setup: Setup) -> None:
    setup.ai.embed_calls = [asyncio.Event(), asyncio.Event()]
    search = setup.with_ai(setup.ai.ports(), again=0.01, within=1)
    async with asyncio.timeout(10):
        assert (await search.sentence("desert camp")).mode == "words_only"
    assert (len(setup.ai.embedded), setup.ai.gave_up) == (2, 2)


async def test_no_second_call_without_budget(setup: Setup) -> None:
    assert await setup.budget.take(SEARCH_LIMIT_NEURONS - 0.01)
    setup.ai.embed_calls = [asyncio.Event()]
    search = setup.with_ai(setup.ai.ports(), again=0.01, within=0.2)
    async with asyncio.timeout(10):
        assert (await search.sentence("desert camp")).mode == "words_only"
    assert len(setup.ai.embedded) == 1


async def test_a_visitor_who_leaves_ends_both_calls(setup: Setup) -> None:
    setup.ai.embed_calls = [asyncio.Event(), asyncio.Event()]
    search = setup.with_ai(setup.ai.ports(), again=0.01)
    found = asyncio.create_task(search.sentence("desert camp"))
    async with asyncio.timeout(10):
        await setup.ai.asked_twice.wait()
    found.cancel()
    with pytest.raises(asyncio.CancelledError):
        await found
    assert setup.ai.gave_up == 2


async def test_the_day_s_budget_for_searches_is_used_up(setup: Setup) -> None:
    right = await setup.example()
    assert await setup.budget.take(SEARCH_LIMIT_NEURONS - 1)
    found = await setup.search.sentence(EXAMPLE)
    assert (found.ids, found.mode) == (right, "no_reading")  # numbers cost next to nothing
    assert setup.ai.read == []
    assert await setup.budget.take(0.99)
    found = await setup.search.sentence("another desert under the stars")
    assert found.mode == "words_only"
    assert len(setup.ai.embedded) == 1


async def test_cloudflare_says_that_the_allowance_is_used_up(setup: Setup) -> None:
    setup.ai.read_error = setup.ai.embed_error = AIBudgetSpent("used up")
    assert (await setup.search.sentence(EXAMPLE)).mode == "words_only"
    assert (await setup.search.sentence("another desert trip")).mode == "words_only"
    assert len(setup.ai.read) == len(setup.ai.embedded) == 1


async def test_the_ai_is_turned_off_or_not_allowed(setup: Setup) -> None:
    right = await setup.example()

    async def no() -> bool:
        return False

    for found in (
        await setup.with_ai(None).sentence(EXAMPLE),
        await setup.search.sentence(EXAMPLE, may_use_ai=no),
    ):
        assert (found.ids, found.mode) == (right, "words_only")
    assert setup.ai.read == setup.ai.embedded == []


async def test_a_saved_answer_needs_no_permission(setup: Setup) -> None:
    setup.ai.says = EXAMPLE_READ
    await setup.search.sentence(EXAMPLE)

    async def never() -> bool:
        raise AssertionError("asked")

    assert (await setup.search.sentence(EXAMPLE, may_use_ai=never)).mode == "full"


@pytest.mark.parametrize("table", ["search_answers", "search_usage"])
async def test_an_answer_that_cannot_be_noted_is_still_given(
    setup: Setup, logs: list[Any], monkeypatch: pytest.MonkeyPatch, table: str
) -> None:
    right = await setup.example()
    setup.ai.says = EXAMPLE_READ

    async def broken(*_: Any, **__: Any) -> None:
        raise RuntimeError(EXAMPLE)

    monkeypatch.setattr(*((Answers, "save") if table == "search_answers" else (Budget, "count")),
                        broken)  # fmt: skip
    assert (await setup.search.sentence(EXAMPLE)).ids == right
    assert [e["event"] for e in logs] == ["search_note_failed"]
    assert "desert" not in str(logs).lower()


async def test_a_visitor_who_leaves_breaks_nothing(setup: Setup) -> None:
    right = await setup.example()
    setup.ai.says, setup.ai.seconds = EXAMPLE_READ, 0.3
    search = asyncio.create_task(setup.search.sentence(EXAMPLE))
    await setup.ai.asked.wait()
    search.cancel()
    with pytest.raises(asyncio.CancelledError):
        await search
    assert await setup.rows(SEARCH_TABLES.answers) == []
    (usage,) = await setup.rows(SEARCH_TABLES.usage)
    assert (usage.searches, usage.neurons > 9) == (0, True)
    assert (await setup.search.sentence(EXAMPLE)).ids == right


# --- sentences of every kind -----------------------------------------------------------------


@pytest.mark.parametrize(
    "sentence", ["under $160", "trips under $160", "😀 🐪", "the", "a tour for me please", "?"]
)
async def test_nothing_left_to_look_for_gives_all_allowed_tours(
    setup: Setup, sentence: str
) -> None:
    await setup.example()
    found = await setup.search.sentence(sentence)
    expected = 5 if "160" in sentence else 6
    assert (len(found.ids), found.mode, found.closest_only) == (expected, "full", False)
    assert setup.ai.read == setup.ai.embedded == []


async def test_one_or_two_words_need_no_reading_model(setup: Setup) -> None:
    async with setup.sessions() as s:
        s.add(Destination(name="Luxor", slug="luxor", country_code="EG"))
        await s.commit()
    await setup.example()
    found = await setup.search.sentence("desert camp")
    assert (found.mode, len(found.ids)) == ("full", 5)
    assert (setup.ai.read, setup.ai.embedded) == ([], ["desert camp"])
    found = await setup.search.sentence("Luxor")
    assert (found.reading.filters, found.ids) == ({"destination": "luxor"}, [])


async def test_a_far_tour_is_not_shown_beside_near_ones(setup: Setup) -> None:
    near = await setup.add("Hot air balloon", (1, 0.1))
    await setup.add("Museum", (0, 1), {"hotel_pickup": True})
    setup.ai.says = {"features": ["hotel_pickup"], "words": "float in the sky"}
    found = await setup.search.sentence("float in the sky, with hotel pickup")
    assert (found.ids, found.closest_only) == ([near], False)


async def test_nothing_near_gives_the_closest(setup: Setup) -> None:
    for i in range(8):
        await setup.add("Museum", (0.1 * i, 1))
    setup.ai.says = {"words": "sushi"}
    found = await setup.search.sentence("a sushi class in tokyo")
    assert (len(found.ids), found.closest_only, found.mode) == (6, True, "full")
    (usage,) = await setup.rows(SEARCH_TABLES.usage)
    assert usage.found_nothing == 1
    (saved,) = await setup.rows(SEARCH_TABLES.answers)
    assert saved.results == 0


async def test_without_the_ai_the_closest_fit_the_filters(setup: Setup) -> None:
    await setup.example()
    search = setup.with_ai(None)
    found = await search.sentence("flamingos under $160")
    assert (len(found.ids), found.closest_only, found.mode) == (5, True, "words_only")
    found = await search.sentence("pink flamingos")
    assert (found.ids, found.closest_only) == ([], False)


async def test_the_closest_without_the_ai_start_with_what_is_confirmed(setup: Setup) -> None:
    confirmed = await setup.add("Museum", (0, 1), {"hotel_pickup": True})
    for _ in range(7):
        await setup.add("Museum", (0, 1))
    found = await setup.with_ai(None).sentence("flamingos with hotel pickup")
    assert (len(found.ids), found.ids[0], found.closest_only) == (6, confirmed, True)


async def test_before_the_meaning_is_indexed_the_closest_fit_the_filters(setup: Setup) -> None:
    await setup.example()
    async with setup.sessions() as s:
        await s.execute(update(SEARCH_TABLES.entries).values(embedding=None))
        await s.commit()
    setup.ai.says = {"max_price": 160, "words": "pink flamingos"}
    found = await setup.search.sentence("pink flamingos under $160")
    assert (len(found.ids), found.closest_only) == (5, True)


async def test_a_call_that_was_not_made_costs_nothing(setup: Setup) -> None:
    setup.ai.engine = None  # one call's budget is given back while the other is asked
    setup.ai.read_error = setup.ai.embed_error = AINotAsked("the circuit is open")
    assert (await setup.search.sentence(EXAMPLE)).mode == "words_only"
    (usage,) = await setup.rows(SEARCH_TABLES.usage)
    assert usage.neurons == 0


async def test_a_script_without_spaces_is_not_one_word(setup: Setup) -> None:
    await setup.search.sentence("200美元以下的沙漠之旅")
    assert len(setup.ai.read) == 1


async def test_no_tour_fits_the_filters(setup: Setup) -> None:
    await setup.example()
    setup.ai.says = {"max_price": 10, "words": "desert"}
    found = await setup.search.sentence("a desert trip under $10")
    assert (found.ids, found.closest_only) == ([], False)


async def test_filters_that_were_chosen_win_over_the_sentence(setup: Setup) -> None:
    await setup.example()
    setup.ai.says = EXAMPLE_READ
    given: Mapping[str, Any] = {"max_price": 100, "month": "2027-03"}
    found = await setup.search.sentence(EXAMPLE, given)
    assert found.reading.filters == {
        "max_price": 100, "month": "2027-03", "features": ["hotel_pickup", "family_friendly"]
    }  # fmt: skip
    assert found.ids == []


async def test_a_chosen_filter_is_not_called_ignored(setup: Setup) -> None:
    sentence = "a desert trip under 5000 EGP"
    assert (await setup.search.sentence(sentence)).reading.ignored == ("max_price",)
    found = await setup.search.sentence(sentence, {"max_price": 160})
    assert (found.reading.filters, found.reading.ignored) == ({"max_price": 160}, ())


async def test_exact_never_asks_the_reading_model(setup: Setup) -> None:
    right = await setup.example()
    found = await setup.search.exact("a desert under $100", {"features": ["hotel_pickup"]})
    assert set(right) < set(found.ids)  # the price in the words is no filter
    assert found.reading.filters == {"features": ["hotel_pickup"]}
    assert (setup.ai.read, setup.ai.embedded) == ([], ["a desert under $100"])
    assert (await setup.search.exact("", {"max_price": 160})).mode == "full"
    setup.ai.embed_error = AIUnavailable("down")
    assert (await setup.search.exact("camel", {})).mode == "words_only"


async def test_a_sentence_with_a_phone_number_is_answered_and_not_kept(setup: Setup) -> None:
    right = await setup.example()
    setup.ai.says = EXAMPLE_READ
    found = await setup.search.sentence(f"{EXAMPLE}, call 01001234567")
    assert found.ids == right
    assert await setup.rows(SEARCH_TABLES.answers) == []


async def test_a_hidden_tour_is_gone_from_the_next_answer(setup: Setup) -> None:
    right = await setup.example()
    setup.ai.says = EXAMPLE_READ
    assert (await setup.search.sentence(EXAMPLE)).ids == right
    async with setup.sessions() as s:
        await s.execute(update(Tour).where(text(f"id = '{right[0]}'")).values(status="hidden"))
        await s.commit()
    assert (await setup.search.sentence(EXAMPLE)).ids == right[1:]


async def test_chosen_features_are_added_to_those_of_the_sentence(setup: Setup) -> None:
    """They are wishes: dropping one of them would hide that a provider said no to it."""
    both = await setup.add("Desert camp", (1, 0), {"family_friendly": True, "hotel_pickup": True})
    await setup.add("Desert race", (1, 0), {"family_friendly": True, "hotel_pickup": False})
    setup.ai.says = {"features": ["hotel_pickup"], "words": "desert"}
    found = await setup.search.sentence(
        "a desert trip with hotel pickup", {"features": ["family_friendly"]}
    )
    assert found.reading.filters["features"] == ["hotel_pickup", "family_friendly"]
    assert found.ids == [both]


@pytest.mark.parametrize(
    "sentence, given, want",
    [
        ("desert under $200", {"min_price": Decimal(300)}, {"min_price": Decimal(300)}),
        ("desert over $200", {"max_price": Decimal(100)}, {"max_price": Decimal(100)}),
        (
            "desert under $200",
            {"min_price": Decimal(50)},
            {"min_price": Decimal(50), "max_price": 200},
        ),
        ("desert for 5 days", {"min_days": 8}, {"min_days": 8}),
    ],
)
async def test_the_other_end_of_a_chosen_range_goes_when_nothing_could_fit(
    setup: Setup, sentence: str, given: dict[str, Any], want: dict[str, Any]
) -> None:
    setup.ai.says = {"words": "desert"}
    assert (await setup.search.sentence(sentence, given)).reading.filters == want


async def test_only_a_sentence_alone_is_noted_as_not_found(setup: Setup) -> None:
    """With filters chosen beside it, or after a change, the filters can be why nothing fits."""
    await setup.add("Desert camp", (1, 0))
    setup.ai.says = {"words": "desert"}
    cheap = {"max_price": Decimal(1)}
    assert (await setup.search.exact("desert", cheap)).ids == []
    assert (await setup.search.sentence("some desert trip", cheap)).ids == []
    assert [(r.results, r.hits) for r in await setup.rows(SEARCH_TABLES.answers)] == [
        (None, 0),
        (None, 0),
    ]
    await setup.search.sentence("some desert trip")
    noted = {r.sentence: (r.results, r.hits) for r in await setup.rows(SEARCH_TABLES.answers)}
    assert noted == {"desert": (None, 0), "some desert trip": (1, 1)}
    (day,) = await setup.rows(SEARCH_TABLES.usage)
    assert (day.searches, day.found_nothing) == (3, 2)
