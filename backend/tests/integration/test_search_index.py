"""The search index stays in step with the tours, with or without an AI that answers."""

import asyncio
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import partial
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr, ValidationError
from sqlalchemy import event, func, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.core.config import Settings
from app.integrations.search import SearchStep, TourSource, search_context
from app.models_registry import SEARCH_TABLES
from app.modules.catalog.models import Category, Destination
from app.modules.tours.models import Tour, TourStatus
from app.modules.users.models import ApprovalStatus, ProviderProfile, UserRole
from app.search.budget import Budget
from app.search.indexing import EmbedStep, Index
from app.search.ports import AIBudgetSpent, AIUnavailable
from app.search.types import Model
from app.search_config import DAY_LIMIT_NEURONS, DIMENSIONS, EMBEDDERS, SEARCH_LIMIT_NEURONS
from tests.conftest import Drain
from tests.factories import make_provider, make_tour, make_user
from tests.helpers import auth_headers

Sessions = async_sessionmaker[AsyncSession]
ENTRIES = SEARCH_TABLES.entries
MODEL = EMBEDDERS[0]


class FakeEmbedder:
    dimensions = DIMENSIONS

    def __init__(self, model: Model = MODEL) -> None:
        self.model = model
        self.asked: list[list[str]] = []
        self.error: Exception | None = None
        self.poison: str | None = None
        self.meanwhile: Callable[[], Any] | None = None

    async def embed(self, texts: Sequence[str], *, query: bool) -> list[list[float]]:
        assert not query
        self.asked.append(list(texts))
        if self.meanwhile is not None:
            await self.meanwhile()
        if self.error is not None:
            raise self.error
        if self.poison is not None and any(self.poison in t for t in texts):
            raise AIUnavailable("HTTP 400")
        return [[1.0, float(len(t) % 7), *([0.0] * (DIMENSIONS - 2))] for t in texts]


class Clock:
    def __init__(self) -> None:
        # A little ahead of the database, which writes the entries' first times after this.
        self.now = utc_now() + timedelta(minutes=1)

    def __call__(self) -> datetime:
        return self.now


class Setup:
    """The index of the real tours, with an embedder and a clock of the test's own."""

    def __init__(self, sessions: Sessions, *embedders: FakeEmbedder) -> None:
        self.sessions = sessions
        self.clock = Clock()
        self.embedders = embedders or (FakeEmbedder(),)
        self.ai = self.embedders[0]
        self.index = Index(TourSource(), SEARCH_TABLES, [e.model for e in self.embedders])
        self.budget = Budget(
            sessions, SEARCH_TABLES, SEARCH_LIMIT_NEURONS, DAY_LIMIT_NEURONS, self.clock
        )
        self.step = EmbedStep(
            self.index,
            self.embedders,
            self.budget,
            delay=lambda attempt: timedelta(minutes=attempt),
            clock=self.clock,
        )

    async def compare(self) -> int:
        return await self.index.compare(self.sessions)

    async def work(self) -> int:
        """Until there is nothing left that is due."""
        total = 0
        while (progress := await self.step.run(self.sessions)).done:
            total += progress.done
        return total

    async def entries(self) -> list[Any]:
        order = (ENTRIES.c.doc_id, ENTRIES.c.model, ENTRIES.c.part)
        async with self.sessions() as s:
            return list((await s.execute(select(ENTRIES).order_by(*order))).all())


@pytest.fixture
def setup(sessions: Sessions) -> Setup:
    return Setup(sessions)


async def add_tour(sessions: Sessions, **fields: Any) -> Tour:
    async with sessions() as s:
        values = {"status": TourStatus.published, "with_image": False} | fields
        tour = await make_tour(s, await make_provider(s), **values)
        await s.commit()
        return tour


async def change(sessions: Sessions, tour: Tour, **values: Any) -> None:
    async with sessions() as s:
        await s.execute(update(Tour).where(Tour.id == tour.id).values(values))
        await s.commit()


# --- an approval, through the whole app ---------------------------------------------------


async def approve(client: AsyncClient, session: AsyncSession) -> Tour:
    provider = await make_provider(session, email="provider@example.com")
    tour = await make_tour(session, provider, status=TourStatus.pending_review,
                           title="Night under the stars")  # fmt: skip
    admin = await make_user(session, role=UserRole.admin)
    r = await client.post(f"/api/v1/admin/tours/{tour.id}/approve", headers=auth_headers(admin))
    assert r.status_code == 200, r.text
    return tour


async def entries_of(session: AsyncSession, tour: Tour) -> list[Any]:
    stmt = select(ENTRIES).where(ENTRIES.c.doc_id == str(tour.id))
    return list((await session.execute(stmt)).all())


async def test_an_approved_tour_has_its_words_at_once_and_meaning_after_the_worker(
    app: FastAPI, client: AsyncClient, db_session: AsyncSession, drain: Drain
) -> None:
    tour = await approve(client, db_session)
    await drain()
    (entry,) = await entries_of(db_session, tour)
    assert entry.embedding is None
    query = select(ENTRIES.c.words.op("@@")(func.websearch_to_tsquery("english", "star")))
    assert await db_session.scalar(query)

    ours = Setup(app.state.worker.sessions)
    app.state.worker.steps.append(SearchStep(ours.step))
    assert (await drain())["search"] == 1
    (entry,) = await entries_of(db_session, tour)
    assert entry.embedding is not None
    assert "Night under the stars" in ours.ai.asked[0][0]


async def test_an_index_that_fails_does_not_touch_the_approval_or_its_email(
    app: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
    drain: Drain,
    outbox: list[tuple[str, str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def broken(self: Index, session: AsyncSession, ids: Sequence[str]) -> int:
        await session.execute(text("SELECT 1/0"))
        return 0

    monkeypatch.setattr(Index, "mark", broken)
    tour = await approve(client, db_session)
    assert (await drain())["outbox"] == 1
    assert [to for to, _, _ in outbox] == ["provider@example.com"]
    assert await entries_of(db_session, tour) == []


async def test_an_ai_that_is_down_does_not_touch_the_email(
    app: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
    drain: Drain,
    outbox: list[tuple[str, str, str]],
) -> None:
    ours = Setup(app.state.worker.sessions)
    ours.ai.error = AIUnavailable("down")
    app.state.worker.steps.append(SearchStep(ours.step))
    tour = await approve(client, db_session)
    await drain()
    assert len(outbox) == 1
    (entry,) = await entries_of(db_session, tour)
    assert (entry.embedding, entry.attempts) == (None, 1)


async def test_a_step_that_breaks_does_not_stop_the_worker(sessions: Sessions) -> None:
    async def run(_: Any) -> Any:
        raise RuntimeError("a surprise")

    result = await SearchStep(SimpleNamespace(run=run)).run(sessions)  # type: ignore[arg-type]
    assert result.done == 0
    assert result.next_due is not None
    assert result.next_due > utc_now()


# --- when the AI doesn't answer -----------------------------------------------------------


async def test_the_entry_is_embedded_when_the_ai_is_back(setup: Setup) -> None:
    await add_tour(setup.sessions)
    await setup.compare()
    setup.ai.error = AIUnavailable("down")
    progress = await setup.step.run(setup.sessions)
    assert (progress.done, progress.next_due) == (0, setup.clock.now + timedelta(minutes=1))
    setup.ai.error = None
    assert await setup.work() == 0  # not yet
    setup.clock.now += timedelta(minutes=1)
    assert await setup.work() == 1
    assert (await setup.entries())[0].embedding is not None


async def test_waits_get_longer(setup: Setup) -> None:
    await add_tour(setup.sessions)
    await setup.compare()
    setup.ai.error = AIUnavailable("down")
    for attempt in (1, 2, 3):
        progress = await setup.step.run(setup.sessions)
        assert progress.next_due == setup.clock.now + timedelta(minutes=attempt)
        setup.clock.now = progress.next_due


async def test_one_text_that_is_always_refused_holds_no_other_back(setup: Setup) -> None:
    for i in range(4):
        await add_tour(setup.sessions, title=f"Tour {i}")
    await setup.compare()
    setup.ai.poison = "Tour 2"
    assert await setup.work() == 0  # all four in one call
    for _ in range(4):
        setup.clock.now += timedelta(minutes=5)
        await setup.work()
    titles = [t.split("\n")[0] for asked in setup.ai.asked[1:] for t in asked]
    assert set(titles) == {"Tour 0", "Tour 1", "Tour 2", "Tour 3"}
    assert sum(e.embedding is None for e in await setup.entries()) == 1


async def test_without_budget_it_waits_for_midnight_utc(setup: Setup) -> None:
    for _ in range(18):  # more than one call's worth
        await add_tour(setup.sessions)
    await setup.compare()
    setup.clock.now = datetime(2027, 1, 10, 15, 0, tzinfo=UTC)
    async with setup.sessions() as s:
        await s.execute(update(ENTRIES).values(next_try_at=setup.clock.now))
        await s.commit()
    assert await setup.budget.take(DAY_LIMIT_NEURONS, indexing=True)
    progress = await setup.step.run(setup.sessions)
    midnight = datetime(2027, 1, 11, tzinfo=UTC)
    assert progress.done == 0
    assert progress.next_due is not None
    assert midnight <= progress.next_due <= midnight + timedelta(minutes=5)
    assert setup.ai.asked == []
    assert {e.attempts for e in await setup.entries()} == {0}
    setup.clock.now = progress.next_due
    assert await setup.work() == 18


async def test_cloudflare_says_that_the_allowance_is_used_up(setup: Setup) -> None:
    await add_tour(setup.sessions)
    await setup.compare()
    setup.ai.error = AIBudgetSpent("used up")
    progress = await setup.step.run(setup.sessions)
    assert progress.next_due is not None
    assert progress.next_due.astimezone(UTC).date() == setup.clock.now.date() + timedelta(days=1)
    assert not await setup.budget.take(1, indexing=True)
    assert (await setup.entries())[0].attempts == 0


async def test_a_call_is_counted_against_the_budget(setup: Setup) -> None:
    await add_tour(setup.sessions, description="camp " * 1_000)
    await setup.compare()
    await setup.work()
    async with setup.sessions() as s:
        spent = await s.scalar(select(SEARCH_TABLES.usage.c.neurons))
    assert spent is not None
    assert Decimal("0.1") < spent < 2


# --- what changed ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "new",
    [
        {"title": "Another title"},
        {"short_description": "Another line."},
        {"description": "Another text."},
        {"included_items": ["Lunch"]},
        {"duration_days": 9},
        {"excluded_items": ["Lunch"]},
        {"price_per_person": Decimal(60)},
    ],
    ids=lambda new: next(iter(new)),
)
async def test_only_the_searched_texts_change_the_index(setup: Setup, new: Any) -> None:
    tour = await add_tour(setup.sessions)
    await setup.compare()
    await setup.work()
    await change(setup.sessions, tour, **new)
    searched = {"title", "short_description", "description", "included_items"}
    expected = 1 if set(new) <= searched else 0
    assert await setup.compare() == expected
    assert await setup.work() == expected


@pytest.mark.parametrize("model", [Destination, Category])
async def test_a_renamed_place_or_category_changes_its_tours(setup: Setup, model: Any) -> None:
    await add_tour(setup.sessions)
    await setup.compare()
    await setup.work()
    async with setup.sessions() as s:
        await s.execute(update(model).values(name="Marsa Alam"))
        await s.commit()
    assert await setup.compare() == 1
    assert await setup.work() == 1
    assert "Marsa Alam" in setup.ai.asked[-1][0]


async def test_text_that_moves_between_two_fields_is_a_change(setup: Setup) -> None:
    tour = await add_tour(setup.sessions, short_description="a b", description="c")
    await setup.compare()
    await change(setup.sessions, tour, short_description="a", description="b c")
    assert await setup.compare() == 1


async def test_nothing_changed_means_no_ai_call_and_no_text_read(
    setup: Setup, engine: AsyncEngine
) -> None:
    await add_tour(setup.sessions)
    await setup.compare()
    await setup.work()
    calls = len(setup.ai.asked)
    statements: list[str] = []

    def seen(_c: Any, _cur: Any, statement: str, *_: Any) -> None:
        statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", seen)
    try:
        assert await setup.compare() == 0
        assert await setup.work() == 0
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", seen)
    assert len(setup.ai.asked) == calls
    # The database made the comparison: no statement asks for the tours' texts themselves.
    assert statements
    assert not any("tours.description," in s.split("FROM")[0] for s in statements)


async def test_what_is_not_included_is_not_searched(setup: Setup) -> None:
    await add_tour(setup.sessions, included_items=["Tea"], excluded_items=["Lunch"])
    await setup.compare()
    await setup.work()
    assert "Tea" in setup.ai.asked[0][0]
    assert "Lunch" not in setup.ai.asked[0][0]
    (entry,) = await setup.entries()
    assert "lunch" not in entry.words


async def test_a_tour_that_nobody_may_see_leaves_the_index(setup: Setup) -> None:
    hidden, suspended, kept = [await add_tour(setup.sessions) for _ in range(3)]
    await add_tour(setup.sessions, status=TourStatus.pending_review)
    await setup.compare()
    assert len(await setup.entries()) == 3
    await change(setup.sessions, hidden, status=TourStatus.hidden)
    async with setup.sessions() as s:
        await s.execute(
            update(ProviderProfile)
            .where(ProviderProfile.id == suspended.provider_id)
            .values(approval_status=ApprovalStatus.suspended)
        )
        await s.commit()
    assert await setup.compare() == 2
    assert [e.doc_id for e in await setup.entries()] == [str(kept.id)]


async def test_a_shorter_text_leaves_no_old_parts(setup: Setup) -> None:
    tour = await add_tour(setup.sessions, description="camp " * 1_000)
    await setup.compare()
    assert [e.part for e in await setup.entries()] == [0, 1, 2, 3]
    await setup.work()
    await change(setup.sessions, tour, description="camp")
    await setup.compare()
    (entry,) = await setup.entries()
    assert (entry.part, entry.embedding) == (0, None)


async def test_the_same_approval_twice_keeps_the_numbers(setup: Setup) -> None:
    tour = await add_tour(setup.sessions)
    await setup.compare()
    await setup.work()
    async with setup.sessions() as s, s.begin():
        await setup.index.mark(s, [str(tour.id)])
    assert (await setup.entries())[0].embedding is not None


async def test_more_changes_than_fit_in_one_round(setup: Setup) -> None:
    for _ in range(5):
        await add_tour(setup.sessions)
    assert await setup.index.compare(setup.sessions, limit=2) == 5
    assert await setup.index.compare(setup.sessions, limit=2, seconds=0) == 0
    assert len(await setup.entries()) == 5


# --- two things at once ---------------------------------------------------------------------


async def test_a_text_that_changed_during_the_ai_call_is_not_saved(setup: Setup) -> None:
    tour = await add_tour(setup.sessions)
    await setup.compare()

    async def edited() -> None:
        setup.ai.meanwhile = None
        await change(setup.sessions, tour, title="Another title")
        await setup.compare()

    setup.ai.meanwhile = edited
    await setup.step.run(setup.sessions)
    assert (await setup.entries())[0].embedding is None
    assert await setup.work() == 1
    assert "Another title" in setup.ai.asked[-1][0]


async def test_a_text_that_changed_before_the_call_is_marked_again(setup: Setup) -> None:
    """The entry still has the words of the old text: its numbers must not be the new text's."""
    tour = await add_tour(setup.sessions, title="Old title")
    gone = await add_tour(setup.sessions)
    await setup.compare()
    await change(setup.sessions, tour, title="Pharaoh")
    await change(setup.sessions, gone, status=TourStatus.hidden)
    assert await setup.work() == 0
    assert await setup.work() == 1
    (entry,) = await setup.entries()
    assert entry.embedding is not None
    assert "pharaoh" in entry.words
    assert not any("Old title" in t for asked in setup.ai.asked for t in asked)


async def test_two_workers_never_embed_the_same_entry(setup: Setup) -> None:
    for i in range(20):
        await add_tour(setup.sessions, title=f"Tour {i}.")
    await setup.compare()
    await asyncio.gather(*(setup.work() for _ in range(3)))
    asked = [t for texts in setup.ai.asked for t in texts]
    assert len(asked) == len(set(asked)) == 20
    assert all(e.embedding is not None for e in await setup.entries())


async def test_two_comparisons_at_once(setup: Setup) -> None:
    tours = [await add_tour(setup.sessions, description="camp " * 1_000) for _ in range(6)]
    await asyncio.gather(*(setup.compare() for _ in range(4)))
    for tour in tours[:3]:
        await change(setup.sessions, tour, description="camp")
    for tour in tours[3:]:
        await change(setup.sessions, tour, status=TourStatus.hidden)
    await asyncio.gather(*(setup.compare() for _ in range(4)))
    assert [e.part for e in await setup.entries()] == [0, 0, 0]


@pytest.mark.parametrize("other", ["compare", "embed", "fail"])
async def test_events_in_another_order_do_not_deadlock(setup: Setup, other: str) -> None:
    """The relay marks one tour per event, in the order of the events, in one transaction."""
    tours = [await add_tour(setup.sessions) for _ in range(2)]
    first, second = sorted(str(t.id) for t in tours)
    if other == "compare":
        work: Any = setup.compare
    else:
        await setup.compare()
        work = partial(setup.step.run, setup.sessions)
        setup.ai.error = AIUnavailable("down") if other == "fail" else None
    asked = asyncio.Event()
    proceed = asyncio.Event()

    async def wait() -> None:
        asked.set()
        await proceed.wait()

    setup.ai.meanwhile = wait
    async with setup.sessions() as s, s.begin():
        if other != "compare":
            running = asyncio.create_task(work())
            await asked.wait()
            for tour in tours:
                await change(setup.sessions, tour, title="Another title")
        await setup.index.mark(s, [second])
        if other == "compare":
            running = asyncio.create_task(work())
        proceed.set()
        await asyncio.sleep(0.3)  # it now waits for us
        await setup.index.mark(s, [first])
    await asyncio.wait_for(running, 5)


async def test_a_worker_that_dies_during_the_call_loses_nothing(setup: Setup) -> None:
    await add_tour(setup.sessions)
    await setup.compare()

    async def killed() -> None:
        raise asyncio.CancelledError

    setup.ai.meanwhile = killed
    with pytest.raises(asyncio.CancelledError):
        await setup.step.run(setup.sessions)
    setup.ai.meanwhile = None
    assert await setup.work() == 0
    setup.clock.now += timedelta(minutes=6)
    assert await setup.work() == 1


async def test_no_connection_is_held_during_the_ai_call(setup: Setup, engine: AsyncEngine) -> None:
    await add_tour(setup.sessions)
    await setup.compare()
    used = []

    async def look() -> None:
        used.append(engine.pool.checkedout())  # type: ignore[attr-defined]

    before = engine.pool.checkedout()  # type: ignore[attr-defined]
    setup.ai.meanwhile = look
    await setup.work()
    assert used == [before]


# --- another model --------------------------------------------------------------------------


async def test_a_second_model_is_filled_and_an_old_one_removed(sessions: Sessions) -> None:
    await add_tour(sessions)
    first = Setup(sessions)
    await first.compare()
    await first.work()
    both = Setup(sessions, first.ai, FakeEmbedder(Model("another", 1)))
    assert await both.compare() == 1
    assert await both.work() == 1
    assert len(first.ai.asked) == 1  # its numbers are still good
    assert {e.model for e in await both.entries()} == {MODEL.name, "another"}
    only_new = Setup(sessions, both.embedders[1])
    await only_new.compare()
    assert [e.model for e in await only_new.entries()] == ["another"]


async def test_another_collection_is_left_alone(setup: Setup) -> None:
    async with setup.sessions() as s:
        entry = {"collection": "hotels", "model": MODEL.name, "doc_id": "1", "part": 0}
        await s.execute(insert(ENTRIES).values(entry | {"fingerprint": "f" * 32, "words": "spa"}))
        await s.commit()
    assert await setup.compare() == 0
    assert await setup.work() == 0
    assert len(await setup.entries()) == 1


# --- settings -------------------------------------------------------------------------------


def settings(**values: Any) -> Settings:
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


@pytest.mark.parametrize("missing", ["cloudflare_account_id", "cloudflare_ai_token"])
@pytest.mark.parametrize("value", [None, ""])
def test_the_ai_needs_both_of_its_values(missing: str, value: str | None) -> None:
    values = {"cloudflare_account_id": "a" * 32, "cloudflare_ai_token": "secret"}
    with pytest.raises(ValidationError, match=missing.upper()) as caught:
        settings(search_ai="on", **(values | {missing: value}))
    assert "secret" not in str(caught.value)


def test_without_the_ai_there_is_no_step() -> None:
    sessions: Any = None
    off = search_context(settings(), None, sessions, lambda: None)
    assert off.step is None
    on = search_context(
        settings(search_ai="on", cloudflare_account_id="a" * 32, cloudflare_ai_token="t"),
        None,
        sessions,
        lambda: None,
    )
    assert on.step is not None


async def test_the_tick_leaves_the_ai_to_the_background(
    app: FastAPI, client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A slow AI would take the time of the jobs after it."""
    ours = Setup(app.state.worker.sessions)
    app.state.worker.steps.append(SearchStep(ours.step))
    await make_tour(db_session, await make_provider(db_session), status=TourStatus.published)
    monkeypatch.setattr(app.state.settings, "jobs_token", SecretStr("t" * 40))
    app.state.notification_wakeup.clear()
    r = await client.post("/internal/tick", headers={"Authorization": f"Bearer {'t' * 40}"})
    assert r.json()["jobs"]["search_changed"] == 1
    assert ours.ai.asked == []
    assert app.state.notification_wakeup.is_set()
