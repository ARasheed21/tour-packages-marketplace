"""GET /api/v1/search/tours."""

from dataclasses import replace
from decimal import Decimal
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.core.config import get_settings
from app.gateway import RateLimiter
from app.integrations.search import SEARCH_CONFIG, TourSource, search_context
from app.models_registry import SEARCH_TABLES
from app.modules.catalog.models import Destination
from app.modules.tours.models import Tour, TourStatus
from app.rate_policies import SMART_SEARCH
from app.search.answers import Answers
from app.search.budget import Budget
from app.search.ports import AIUnavailable
from app.search.service import Search
from app.search_config import DAY_LIMIT_NEURONS, EMBEDDERS, READER, SEARCH_LIMIT_NEURONS
from tests.factories import make_tour_date
from tests.integration.test_search_lists import add
from tests.integration.test_search_service import EXAMPLE, EXAMPLE_READ, FakeAI

URL = "/api/v1/search/tours"
KEPT = "public, max-age=0, s-maxage=60"


@pytest.fixture
def ai(app: FastAPI) -> FakeAI:
    """The app's search, with models that the test answers for."""
    fake, sessions = FakeAI(), app.state.worker.sessions
    budget = Budget(sessions, SEARCH_TABLES, SEARCH_LIMIT_NEURONS, DAY_LIMIT_NEURONS, utc_now)
    answers = Answers(sessions, SEARCH_TABLES, (READER, EMBEDDERS[0]), "1")
    search = Search(sessions, TourSource(), SEARCH_TABLES, SEARCH_CONFIG, answers, budget,
                    fake.ports(), utc_now)  # fmt: skip
    app.state.search = replace(app.state.search, search=search)
    return fake


async def ask(client: AsyncClient, q: str | None = None, **params: Any) -> dict[str, Any]:
    r = await client.get(URL, params=params if q is None else {"q": q, **params})
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


async def example(session: AsyncSession) -> list[Tour]:
    both = {"family_friendly": True, "hotel_pickup": True}
    cheap = {"price_per_person": Decimal(150)}
    camp = await add(session, "Desert camp", (1, 0), both, **cheap)
    walk = await add(session, "Desert walk", (1, 0), {"hotel_pickup": True}, **cheap)
    await add(session, "Desert palace", (1, 0), both, price_per_person=Decimal(250))
    return [camp, walk]


async def test_the_example(client: AsyncClient, db_session: AsyncSession, ai: FakeAI) -> None:
    camp, walk = await example(db_session)
    ai.says = EXAMPLE_READ
    body = await ask(client, EXAMPLE)
    assert [t["id"] for t in body["items"]] == [str(camp.id), str(walk.id)]
    assert [t["not_confirmed"] for t in body["items"]] == [[], ["family_friendly"]]
    assert (body["mode"], body["closest_only"]) == ("full", False)
    assert body["understood"] == {
        "destination": None, "category": None, "min_price": None, "max_price": "200.00",
        "min_duration": None, "max_duration": None, "group_size": None, "min_rating": None,
        "month": None, "features": ["hotel_pickup", "family_friendly"], "words": "desert",
        "ignored": [],
    }  # fmt: skip


async def test_a_card_is_the_one_of_the_list(
    client: AsyncClient, db_session: AsyncSession, ai: FakeAI
) -> None:
    tour = await add(db_session, "Desert camp", with_image=True)
    await make_tour_date(db_session, tour, price_per_person=Decimal(90))
    (card,) = (await ask(client, "desert camp"))["items"]
    (listed,) = (await client.get("/api/v1/tours")).json()["items"]
    assert card == listed | {"not_confirmed": []}
    assert card["prices_differ"] is True


async def test_what_was_understood_can_be_sent_back(
    client: AsyncClient, db_session: AsyncSession, ai: FakeAI
) -> None:
    db_session.add(Destination(name="Siwa", slug="siwa", country_code="EG"))
    await example(db_session)
    later = utc_now().year + 1
    ai.says = {
        "max_price": 200, "min_days": 1, "max_days": 3, "month": f"{later}-03", "group_size": 2,
        "min_rating": 4, "destination": "Siwa", "features": ["hotel_pickup"], "words": "desert",
    }  # fmt: skip
    sentence = (
        "a desert trip to siwa with pickup, under $200, at least 1 day and at most 3 days, "
        f"march {later}, for 2 people, rated 4"
    )
    understood = (await ask(client, sentence))["understood"]
    sent = {k: v for k, v in understood.items() if v not in (None, []) and k != "ignored"}
    assert set(sent) == {
        "max_price", "min_duration", "max_duration", "month", "group_size", "min_rating",
        "destination", "features", "words",
    }  # fmt: skip
    again = await ask(client, **sent)
    assert again["understood"] == understood
    assert len(ai.read) == 1


async def test_a_removed_filter_stays_away(
    client: AsyncClient, db_session: AsyncSession, ai: FakeAI
) -> None:
    await example(db_session)
    body = await ask(client, words="desert under $200", features="hotel_pickup")
    assert len(body["items"]) == 3
    assert body["understood"]["max_price"] is None
    assert ai.read == []


async def test_filters_beside_the_sentence_win(
    client: AsyncClient, db_session: AsyncSession, ai: FakeAI
) -> None:
    await example(db_session)
    ai.says = EXAMPLE_READ
    body = await ask(client, EXAMPLE, max_price="300", max_duration=5)
    assert len(body["items"]) == 3
    assert body["understood"]["max_price"] == "300.00"
    assert body["understood"]["max_duration"] == 5


async def test_a_price_in_another_currency_is_reported(client: AsyncClient, ai: FakeAI) -> None:
    ai.says = {"words": "desert"}
    understood = (await ask(client, "a desert trip under 5,000 EGP"))["understood"]
    assert (understood["max_price"], understood["ignored"]) == (None, ["max_price"])


@pytest.mark.parametrize(
    "params",
    [
        {"q": "x" * 201},
        {"words": "x" * 201},
        {"q": "a\x00b"},
        {"q": "desert", "words": "desert"},
        {"q": "desert", "features": "free_beer"},
        {"words": "desert", "month": "2027-13"},
        {"words": "desert", "max_price": "-1"},
        {"words": "desert", "group_size": "0"},
    ],
    ids=str,
)
async def test_wrong_requests(client: AsyncClient, ai: FakeAI, params: dict[str, str]) -> None:
    r = await client.get(URL, params=params)
    assert r.status_code == 422
    assert "desert" not in r.text and "xxx" not in r.text
    assert ai.read == ai.embedded == []


@pytest.mark.parametrize("params", [{}, {"q": ""}, {"q": " ", "words": ""}, {"q": "😀"}], ids=str)
async def test_without_a_question_all_tours_are_there(
    client: AsyncClient, db_session: AsyncSession, ai: FakeAI, params: dict[str, str]
) -> None:
    await example(db_session)
    assert len((await ask(client, **params))["items"]) == 3
    assert (await ask(client, min_price="0"))["understood"]["min_price"] == "0.00"


@pytest.mark.parametrize("q", ["$99.9999 desert", "rated 4.555 desert", "🐪" * 200, "ﷺ" * 200,
                               "\\' | & ! :* desert", "١٢٣٤٥٦٧٨٩٠" * 20])  # fmt: skip
async def test_odd_sentences_are_answered(client: AsyncClient, ai: FakeAI, q: str) -> None:
    ai.says = {"max_price": 99.9999, "min_rating": 4.555, "words": "\ud800 \x00 desert"}
    await ask(client, f"under {q}"[:200])


async def test_only_a_full_answer_may_be_kept_by_the_edge(
    client: AsyncClient, db_session: AsyncSession, ai: FakeAI
) -> None:
    await example(db_session)

    async def control(q: str) -> tuple[str, str]:
        r = await client.get(URL, params={"q": q})
        return r.json()["mode"], r.headers["Cache-Control"]

    ai.says = {"words": "desert"}
    assert await control("camels in the desert") == ("full", KEPT)
    ai.read_error = AIUnavailable("down")
    assert await control("sand in the desert") == ("no_reading", "no-store")
    ai.embed_error = AIUnavailable("down")
    assert await control("stars in the desert") == ("words_only", "no-store")
    r = await client.get(URL, params={"q": "x" * 201})
    assert r.headers["Cache-Control"] == "no-store"


async def test_the_11th_new_sentence_in_a_minute_goes_without_the_ai(
    app: FastAPI, client: AsyncClient, db_session: AsyncSession, ai: FakeAI
) -> None:
    app.state.rate_limiter.enabled = True
    await example(db_session)
    ai.says = {"words": "desert"}
    for i in range(10):
        assert (await ask(client, f"desert trip number {i}"))["mode"] == "full"
    r = await client.get(URL, params={"q": "one more desert trip"})
    assert (r.status_code, r.json()["mode"]) == (200, "words_only")
    assert len(r.json()["items"]) == 3
    assert "smart" not in str(r.headers)
    # A sentence that is known costs nothing, and still gets everything.
    assert (await ask(client, "desert trip number 3"))["mode"] == "full"
    assert len(ai.read) == 10


async def test_one_address_can_t_use_up_the_day_for_everyone() -> None:
    limiter = RateLimiter()
    allowed = [await limiter.allows(SMART_SEARCH, "a") for _ in range(11)]
    assert allowed == [True] * 10 + [False]
    # A new sentence costs about 9.4 of the day's 9,000 neurons.
    assert [(i.amount, i.get_expiry()) for i in SMART_SEARCH.items] == [(10, 60), (100, 86_400)]


@pytest.mark.parametrize("name", ["q", "words"])
async def test_the_edge_doesn_t_keep_what_we_don_t(
    client: AsyncClient, ai: FakeAI, name: str
) -> None:
    for private in ("sara@example.com", "call 01001234567"):
        r = await client.get(URL, params={name: f"desert camp for {private}"})
        assert (r.json()["mode"], r.headers["cache-control"]) == ("full", "no-store")


async def test_no_log_line_holds_the_sentence(
    client: AsyncClient, db_session: AsyncSession, ai: FakeAI, capfd: pytest.CaptureFixture[str]
) -> None:
    ai.read_error = RuntimeError("flamingo")
    ai.embed_error = AIUnavailable("HTTP 500")
    await ask(client, "a flamingo in the desert")
    await client.get(URL, params={"q": "flamingo" * 50})
    logs = "".join(capfd.readouterr())
    assert "search_ai_broke" in logs and "search_ai_failed" in logs and '"status": 422' in logs
    assert "flamingo" not in logs


async def test_a_session_of_the_app_forgets_the_test(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Without the fake: the AI is off in tests, and the counts are in the test's transaction."""
    assert (await ask(client, "desert camels"))["mode"] == "words_only"
    usage = (await db_session.execute(select(SEARCH_TABLES.usage))).one()
    assert (usage.searches, usage.without_ai, usage.found_nothing) == (1, 1, 1)


async def test_the_real_models_are_asked_when_the_ai_is_on(
    app: FastAPI, client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Everything but the network."""
    asked: list[tuple[str, dict[str, Any]]] = []

    def cloudflare(request: httpx.Request) -> httpx.Response:
        model = request.url.path.split("/ai/run/")[1]
        asked.append((model, dict(request.headers)))
        if model == READER.name:
            said = '{"max_price": 200, "words": "desert"}'
            return httpx.Response(
                200, json={"result": {"choices": [{"message": {"content": said}}]}}
            )
        return httpx.Response(200, json={"result": {"data": [[1.0] + [0.0] * 767]}})

    settings = get_settings().model_copy(
        update={"search_ai": "on", "cloudflare_account_id": "acc",
                "cloudflare_ai_token": SecretStr("secret")}
    )  # fmt: skip
    context = search_context(settings, None, app.state.worker.sessions, wake=lambda: None)
    models = context.search._ai
    assert models is not None
    for model in (models.reader, models.embedder):
        model._http.transport = httpx.MockTransport(cloudflare)  # type: ignore[attr-defined]
    app.state.search = context
    camp, walk = await example(db_session)
    body = await ask(client, "somewhere in the desert under $200")
    assert {t["id"] for t in body["items"]} == {str(camp.id), str(walk.id)}
    assert (body["mode"], body["understood"]["max_price"]) == ("full", "200.00")
    assert sorted(m for m, _ in asked) == sorted([READER.name, EMBEDDERS[0].name])
    assert all(h["authorization"] == "Bearer secret" for _, h in asked)


async def test_a_tour_that_was_hidden_meanwhile_is_left_out(
    client: AsyncClient, db_session: AsyncSession, ai: FakeAI, monkeypatch: pytest.MonkeyPatch
) -> None:
    camp, walk = await example(db_session)
    ai.says = EXAMPLE_READ
    counted = Search._counted

    async def hides(self: Search, *args: Any) -> None:
        await counted(self, *args)
        camp.status = TourStatus.hidden
        await db_session.flush()

    monkeypatch.setattr(Search, "_counted", hides)
    assert [t["id"] for t in (await ask(client, EXAMPLE))["items"]] == [str(walk.id)]
