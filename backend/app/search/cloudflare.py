"""Both models on Cloudflare Workers AI, through its REST API. One try per call: a visitor waits
for it, and search goes on without it."""

import asyncio
import json
import math
from collections.abc import Callable, Sequence
from datetime import date
from typing import Any

import httpx

from app.search.budget import estimated_neurons
from app.search.ports import AIBudgetSpent, AINotAsked, AIUnavailable, HttpClient
from app.search.prompt import Example, answer_schema, instructions
from app.search.types import Filter, Model

OnUsage = Callable[[str, int, int], None]  # model, tokens in, tokens out

_ADDRESS = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}"
_ALLOWANCE_USED_UP = 3036
SECONDS = 10.0
_MOST_TOKENS_OUT = 250
_USUAL_TOKENS_OUT = 80
_MOST_TRIES_TO_PARSE = 20

# These take OpenAI's form of a chat, and think before they answer unless told not to.
_CHAT_MODELS = frozenset({"@cf/google/gemma-4-26b-a4b-it", "@cf/zai-org/glm-4.7-flash"})


class _WorkersAI:
    def __init__(
        self,
        http: HttpClient,
        account_id: str,
        token: str,
        model: Model,
        on_usage: OnUsage | None = None,
        seconds: float = SECONDS,
        not_sent: tuple[type[Exception], ...] = (),
    ) -> None:
        """`not_sent`: the client's errors that mean that it didn't make the call."""
        self._not_sent = not_sent
        self.model = model
        self._seconds = seconds
        self._http = http
        self._url = _ADDRESS.format(account=account_id, model=model.name)
        self._headers = {"Authorization": f"Bearer {token}"}
        self._on_usage = on_usage

    async def _run(self, body: dict[str, Any]) -> dict[str, Any]:
        """The model's `result`. Whatever goes wrong becomes AIUnavailable, without its cause: a
        library's error or Cloudflare's text could repeat the visitor's sentence."""
        failure: AIUnavailable
        try:
            # For the whole call. The client's own limit starts again with every piece it gets.
            async with asyncio.timeout(self._seconds):
                response = await self._http.request(
                    "POST", self._url, safe=False, headers=self._headers, json=body
                )
        except Exception as exc:
            kind = AINotAsked if isinstance(exc, self._not_sent) else AIUnavailable
            failure = kind(type(exc).__name__)
        else:
            answer = _json(response)
            result = answer.get("result")
            if response.is_success and isinstance(result, dict):
                self._report(result)
                return result
            failure = _refusal(response, answer)
        raise failure

    def _report(self, result: dict[str, Any]) -> None:
        usage = result.get("usage")
        if self._on_usage is None or not isinstance(usage, dict):
            return
        tokens = [usage.get(name) or 0 for name in ("prompt_tokens", "completion_tokens")]
        if all(isinstance(n, int | float) for n in tokens):
            self._on_usage(self.model.name, int(tokens[0]), int(tokens[1]))


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        answer = response.json()
    except (ValueError, RecursionError):
        return {}
    return answer if isinstance(answer, dict) else {}


def _refusal(response: httpx.Response, answer: dict[str, Any]) -> AIUnavailable:
    errors = answer.get("errors")
    codes = (
        [e.get("code") for e in errors if isinstance(e, dict)] if isinstance(errors, list) else []
    )
    if _ALLOWANCE_USED_UP in codes:
        return AIBudgetSpent("the daily allowance is used up")
    known = ", ".join(str(code) for code in codes if isinstance(code, int))
    return AIUnavailable(f"HTTP {response.status_code} {known}".strip())


class WorkersAIReader(_WorkersAI):
    def __init__(
        self,
        http: HttpClient,
        account_id: str,
        token: str,
        model: Model,
        *,
        examples: Sequence[Example] = (),
        on_usage: OnUsage | None = None,
        seconds: float = SECONDS,
        not_sent: tuple[type[Exception], ...] = (),
    ) -> None:
        super().__init__(http, account_id, token, model, on_usage, seconds, not_sent)
        self._examples = examples

    def neurons(self, sentence: str, filters: Sequence[Filter], today: date) -> float:
        texts = [instructions(filters, today, self._examples), sentence]
        return estimated_neurons(self.model, texts, _USUAL_TOKENS_OUT)

    async def read(self, sentence: str, filters: Sequence[Filter], today: date) -> dict[str, Any]:
        schema: dict[str, Any] = answer_schema(filters)
        body: dict[str, Any] = {
            "messages": [
                {"role": "system", "content": instructions(filters, today, self._examples)},
                {"role": "user", "content": sentence},
            ],
            "temperature": 0,
        }
        if self.model.name in _CHAT_MODELS:
            body["max_completion_tokens"] = _MOST_TOKENS_OUT
            body["chat_template_kwargs"] = {"enable_thinking": False}
            schema = {"name": "filters", "schema": schema}
        else:
            body["max_tokens"] = _MOST_TOKENS_OUT
        body["response_format"] = {"type": "json_schema", "json_schema": schema}
        answer = _first_object(_said(await self._run(body)))
        if answer is None:
            raise AIUnavailable("unreadable answer")
        return answer


def _said(result: dict[str, Any]) -> Any:
    if "response" in result:
        return result["response"]
    try:
        return result["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return None


def _first_object(said: Any) -> dict[str, Any] | None:
    """The first JSON object. Not every model promises clean JSON: some write text around it."""
    if isinstance(said, dict):
        return said
    if not isinstance(said, str):
        return None
    decoder, at = json.JSONDecoder(), -1
    for _ in range(_MOST_TRIES_TO_PARSE):
        at = said.find("{", at + 1)
        if at < 0:
            return None
        try:
            found, _end = decoder.raw_decode(said, at)
        except (ValueError, RecursionError):
            continue
        if isinstance(found, dict):
            return found
    return None


class WorkersAIEmbedder(_WorkersAI):
    def __init__(
        self,
        http: HttpClient,
        account_id: str,
        token: str,
        model: Model,
        dimensions: int,
        *,
        on_usage: OnUsage | None = None,
        seconds: float = SECONDS,
        not_sent: tuple[type[Exception], ...] = (),
    ) -> None:
        super().__init__(http, account_id, token, model, on_usage, seconds, not_sent)
        self.dimensions = dimensions

    async def embed(self, texts: Sequence[str], *, query: bool) -> list[list[float]]:
        if not texts:
            return []
        result = await self._run(self._body(list(texts), query))
        vectors = _vectors(result.get("data"))
        if len(vectors) != len(texts) or not all(self._usable(v) for v in vectors):
            raise AIUnavailable("unreadable numbers")
        return [[float(n) for n in vector] for vector in vectors]

    def _body(self, texts: list[str], query: bool) -> dict[str, Any]:
        """Each model has its own way to tell a question from a text."""
        if "qwen3-embedding" in self.model.name:
            return {"queries" if query else "documents": texts}
        if "embeddinggemma" in self.model.name:
            start = "task: search result | query: " if query else "title: none | text: "
            return {"input": [start + text for text in texts], "dimensions": self.dimensions}
        return {"text": texts, "truncate_inputs": True}

    def _usable(self, vector: Any) -> bool:
        return (
            isinstance(vector, list)
            and len(vector) == self.dimensions
            and all(type(n) in (int, float) and math.isfinite(n) for n in vector)
            # The column holds numbers of 16 bits, up to 65,504 and in small steps.
            and 0.001 <= max(map(abs, vector)) <= 60_000
        )


def _vectors(data: Any) -> list[Any]:
    if not isinstance(data, list):
        return []
    if data and all(isinstance(d, dict) and isinstance(d.get("index"), int) for d in data):
        return [d.get("embedding") for d in sorted(data, key=lambda d: d["index"])]
    return data
