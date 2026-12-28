import asyncio
import json
from collections.abc import Callable
from datetime import date
from typing import Any

import httpx
import pytest

from app.search.cloudflare import WorkersAIEmbedder, WorkersAIReader
from app.search.ports import AIBudgetSpent, AINotAsked, AIUnavailable
from app.search.prompt import answer_schema, instructions
from app.search.types import Model
from tests.unit.search.fakes import FILTERS

TODAY = date(2027, 1, 10)
SENTENCE = "secret desert trip for my family"
GRANITE = Model("@cf/ibm-granite/granite-4.0-h-micro", 1542, 10158)
GEMMA = Model("@cf/google/gemma-4-26b-a4b-it", 9091, 27273)
BGE = Model("@cf/baai/bge-m3", 1075)
QWEN = Model("@cf/qwen/qwen3-embedding-0.6b", 1075)
EMBEDDING_GEMMA = Model("@cf/google/embeddinggemma-2", 154)

Answer = httpx.Response | Exception


class FakeHttp:
    def __init__(self, answer: Answer | Callable[[], Answer]) -> None:
        self.answer = answer
        self.calls: list[dict[str, Any]] = []

    async def request(
        self, method: str, url: str, *, safe: bool = False, **kwargs: Any
    ) -> httpx.Response:
        self.calls.append({"method": method, "url": url, "safe": safe, **kwargs})
        answer = self.answer() if callable(self.answer) else self.answer
        if isinstance(answer, Exception):
            raise answer
        return answer


def ok(result: Any) -> httpx.Response:
    return httpx.Response(200, json={"result": result, "success": True, "errors": []})


def reader(http: FakeHttp, model: Model = GRANITE, **kwargs: Any) -> WorkersAIReader:
    return WorkersAIReader(http, "acc", "tok", model, **kwargs)


def embedder(http: FakeHttp, model: Model = BGE, dimensions: int = 2) -> WorkersAIEmbedder:
    return WorkersAIEmbedder(http, "acc", "tok", model, dimensions)


async def test_the_reader_asks_once_with_the_key_in_the_header() -> None:
    http = FakeHttp(ok({"response": {"max_price": 200}, "usage": {}}))
    assert await reader(http).read(SENTENCE, FILTERS, TODAY) == {"max_price": 200}
    [call] = http.calls
    assert call["method"] == "POST"
    assert call["safe"] is False
    assert call["url"] == (
        "https://api.cloudflare.com/client/v4/accounts/acc/ai/run/" + GRANITE.name
    )
    assert call["headers"] == {"Authorization": "Bearer tok"}
    body = call["json"]
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert body["messages"][1]["content"] == SENTENCE
    assert SENTENCE not in body["messages"][0]["content"]
    assert body["temperature"] == 0
    assert body["response_format"]["type"] == "json_schema"


async def test_a_model_that_thinks_is_told_not_to() -> None:
    http = FakeHttp(ok({"choices": [{"message": {"content": '{"max_days": 2}'}}]}))
    assert await reader(http, GEMMA).read(SENTENCE, FILTERS, TODAY) == {"max_days": 2}
    body = http.calls[0]["json"]
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["response_format"]["json_schema"]["schema"]["type"] == "object"


@pytest.mark.parametrize(
    "text",
    [
        '{"max_price": 200}',
        'Sure! Here it is:\n```json\n{"max_price": 200}\n```\nAnything else?',
        '{oops} {"max_price": 200} {"max_price": 300}',
        '[{"max_price": 200}]',
    ],
)
async def test_an_answer_with_text_around_the_json_is_read(text: str) -> None:
    http = FakeHttp(ok({"response": text}))
    assert await reader(http).read(SENTENCE, FILTERS, TODAY) == {"max_price": 200}


@pytest.mark.parametrize(
    "answer",
    [
        httpx.ConnectError(f"no route for {SENTENCE}"),
        TimeoutError(SENTENCE),
        RuntimeError(SENTENCE),
        httpx.Response(500, text=SENTENCE),
        httpx.Response(429, json={"errors": [{"code": 3040, "message": SENTENCE}]}),
        httpx.Response(401, json={"errors": [{"code": 10000, "message": SENTENCE}]}),
        httpx.Response(400, json=[SENTENCE]),
        httpx.Response(200, text=SENTENCE),
        httpx.Response(200, json=[SENTENCE]),
        httpx.Response(200, json={"result": None}),
        ok({"response": SENTENCE}),
        ok({"response": "{" * 5000}),
        ok({"response": None}),
        ok({"choices": []}),
        ok({"choices": [{"message": {"content": None}}]}),
    ],
)
async def test_errors_never_hold_the_sentence(answer: Answer) -> None:
    for ask in (
        reader(FakeHttp(answer)).read(SENTENCE, FILTERS, TODAY),
        embedder(FakeHttp(answer)).embed([SENTENCE], query=True),
    ):
        with pytest.raises(AIUnavailable) as caught:
            await ask
        error: BaseException = caught.value
        assert not isinstance(error, AIBudgetSpent)
        assert SENTENCE not in str(error) + repr(error)
        # A log line with the traceback prints these too.
        assert error.__cause__ is None
        assert error.__suppress_context__ or error.__context__ is None


async def test_the_used_up_allowance_is_told_apart() -> None:
    answer = httpx.Response(429, json={"errors": [{"code": 3036, "message": "neurons"}]})
    with pytest.raises(AIBudgetSpent):
        await reader(FakeHttp(answer)).read(SENTENCE, FILTERS, TODAY)
    with pytest.raises(AIBudgetSpent):
        await embedder(FakeHttp(answer)).embed(["a"], query=False)


async def test_what_a_call_used_is_reported() -> None:
    used: list[tuple[str, int, int]] = []
    http = FakeHttp(
        ok({"response": "{}", "usage": {"prompt_tokens": 600, "completion_tokens": 80}})
    )
    await reader(http, on_usage=lambda *u: used.append(u)).read(SENTENCE, FILTERS, TODAY)
    assert used == [(GRANITE.name, 600, 80)]


@pytest.mark.parametrize(
    "model, query, body",
    [
        (BGE, True, {"text": ["a", "b"], "truncate_inputs": True}),
        (BGE, False, {"text": ["a", "b"], "truncate_inputs": True}),
        (QWEN, True, {"queries": ["a", "b"]}),
        (QWEN, False, {"documents": ["a", "b"]}),
        (EMBEDDING_GEMMA, True, {"input": ["task: search result | query: a",
                                           "task: search result | query: b"], "dimensions": 2}),
        (EMBEDDING_GEMMA, False, {"input": ["title: none | text: a", "title: none | text: b"],
                                  "dimensions": 2}),
    ],
)  # fmt: skip
async def test_each_embedder_gets_its_own_shape(
    model: Model, query: bool, body: dict[str, Any]
) -> None:
    result: dict[str, Any] = {"data": [[1, 0], [0, 1]]}
    if model is EMBEDDING_GEMMA:
        result = {"data": [{"index": 1, "embedding": [0, 1]}, {"index": 0, "embedding": [1, 0]}]}
    http = FakeHttp(ok(result))
    assert await embedder(http, model).embed(["a", "b"], query=query) == [[1.0, 0.0], [0.0, 1.0]]
    assert http.calls[0]["json"] == body


async def test_nothing_to_embed_asks_nothing() -> None:
    http = FakeHttp(ok({}))
    assert await embedder(http).embed([], query=False) == []
    assert http.calls == []


@pytest.mark.parametrize(
    "data",
    [
        [[1, 0]],  # one missing
        [[1, 0], [1]],  # too short
        [[1, 0], [0, 0]],  # no direction
        [[1, 0], [1, "x"]],
        [[1, 0], [1e6, 0]],  # more than the column can hold
        [[1, 0], [1e-9, 0]],  # nothing, once it is in the column
        [[1, 0], None],
        [[1, 0], [True, False]],
        "text",
    ],
)
async def test_numbers_that_cannot_be_used_are_refused(data: Any) -> None:
    with pytest.raises(AIUnavailable):
        await embedder(FakeHttp(ok({"data": data}))).embed(["a", "b"], query=False)


async def test_a_number_that_is_not_finite_is_refused() -> None:
    content = b'{"result": {"data": [[NaN, 1]]}}'
    with pytest.raises(AIUnavailable):
        await embedder(FakeHttp(httpx.Response(200, content=content))).embed(["a"], query=True)


async def test_a_call_that_was_not_made_is_told_apart() -> None:
    class Closed(Exception): ...

    for error, expected in ((Closed(), AINotAsked), (RuntimeError(), AIUnavailable)):
        model = WorkersAIEmbedder(
            FakeHttp(error), "account", "token", EMBEDDING_GEMMA, 2, not_sent=(Closed,)
        )
        with pytest.raises(AIUnavailable) as caught:
            await model.embed(["a"], query=True)
        assert type(caught.value) is expected


def test_the_instructions_name_every_filter() -> None:
    text = instructions(FILTERS, TODAY, examples=(("camp for two", {"group_size": 2}),))
    for item in FILTERS:
        assert item.name in text
        assert item.hint in text
    assert "hotel_pickup" in text
    assert "2027-01-10" in text
    assert '{"group_size":2}' in text


def test_the_schema_allows_only_the_filters() -> None:
    schema = answer_schema(FILTERS)
    assert set(schema["properties"]) == {f.name for f in FILTERS} | {"words"}
    assert schema["additionalProperties"] is False
    assert "hotel_pickup" in schema["properties"]["features"]["items"]["enum"]
    json.dumps(schema)


async def test_an_answer_that_trickles_in_is_given_up() -> None:
    """The client's own limit holds for each piece of an answer, not for all of them together."""

    class Slow(FakeHttp):
        async def request(self, *_: Any, **__: Any) -> httpx.Response:
            await asyncio.sleep(5)
            return ok({"data": [[1.0, 2.0]]})

    ours = WorkersAIEmbedder(Slow(ok({})), "acc", "tok", BGE, 2, seconds=0.05)
    with pytest.raises(AIUnavailable, match="TimeoutError"):
        await ours.embed(["a"], query=False)
