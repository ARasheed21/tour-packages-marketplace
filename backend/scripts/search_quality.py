"""Compare Workers AI models on the test searches in tests/search_quality.

    CLOUDFLARE_ACCOUNT_ID=... CLOUDFLARE_AI_TOKEN=... python scripts/search_quality.py results/

Runs in GitHub Actions (.github/workflows/search-quality.yml). One run of all models takes about a
quarter of the free daily allowance. READERS and EMBEDDERS choose fewer models, by part of a name.
Writes `answers.json` (what each model said) and `results.md` (the table)."""

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # allow `python scripts/x.py`

import asyncio
import base64
import gzip
import json
import math
import os
import struct
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from app.gateway.outbound import CircuitBreaker, ResilientClient
from app.search.cloudflare import WorkersAIEmbedder, WorkersAIReader
from app.search.ports import AIBudgetSpent, AIUnavailable
from app.search.quality import found_in_first, reading_is_right
from app.search.reading import checked, folded, read_by_rules
from app.search.texts import parts
from app.search.types import Document, Model, Reading
from app.search_config import EXAMPLES, FILTERS, IGNORED_WORDS

DATA = Path(__file__).resolve().parents[1] / "tests" / "search_quality"

# Prices from https://developers.cloudflare.com/workers-ai/platform/pricing/ on 2026-12-26.
READERS = (
    Model("@cf/ibm-granite/granite-4.0-h-micro", 1542, 10158),
    Model("@cf/google/gemma-4-26b-a4b-it", 9091, 27273),
    Model("@cf/meta/llama-3.1-8b-instruct", 25608, 75147),
    Model("@cf/zai-org/glm-4.7-flash", 5500, 36400),
)
EMBEDDERS = (
    (Model("@cf/baai/bge-m3", 1075), 1024),
    (Model("@cf/qwen/qwen3-embedding-0.6b", 1075), 1024),
    (Model("@cf/google/embeddinggemma-2", 154), 768),
)
AT_ONCE = 4
BATCH = 16
TIMEOUT = 30.0  # seconds
LOG_LINE = 8_000  # characters

Tour = dict[str, Any]
Search = dict[str, Any]


class Names:
    """Finds a place or category by its name, as the marketplace's own list will."""

    def __init__(self, tours: Sequence[Tour]) -> None:
        self._keys = {
            kind: {self._plain(t[kind]): self._plain(t[kind]).replace(" ", "-") for t in tours}
            for kind in ("destination", "category")
        }

    @staticmethod
    def _plain(name: str) -> str:
        return " ".join(folded(name).replace("-", " ").split())

    async def resolve(self, name: str, text: str) -> str | None:
        return self._keys[name].get(self._plain(text))


def fits(tour: Tour, filters: Mapping[str, Any]) -> bool:
    """Whether a tour may be shown for these filters. An unanswered feature does not hide it."""

    def slug(name: str) -> str:
        return str(name).lower().replace(" ", "-")

    return all(
        (
            tour["price"] <= filters.get("max_price", math.inf),
            tour["price"] >= filters.get("min_price", 0),
            tour["days"] <= filters.get("max_days", math.inf),
            tour["days"] >= filters.get("min_days", 0),
            tour["group"] >= filters.get("group_size", 0),
            "min_rating" not in filters,  # the test tours have no reviews
            filters.get("month", tour["months"][0]) in tour["months"],
            filters.get("destination", slug(tour["destination"])) == slug(tour["destination"]),
            filters.get("category", slug(tour["category"])) == slug(tour["category"]),
            all(tour["features"].get(f) is not False for f in filters.get("features", [])),
        )
    )


def text_of(tour: Tour) -> str:
    """As the index gives it to the embedder (app/integrations/search.py, app/search/texts.py)."""
    text = f"{tour['text']}\nIncluded: {', '.join(tour['included'])}"
    keywords = f"{tour['destination']}, {tour['category']}"
    (whole,) = parts(Document(tour["key"], tour["title"], keywords, text))
    return whole


def ranked(
    tours: Sequence[Tour], near: Mapping[str, float], filters: Mapping[str, Any]
) -> list[str]:
    """Allowed tours, first those with the most confirmed features, then the nearest."""
    wished = filters.get("features", [])
    rows = [
        (-sum(t["features"].get(f) is True for f in wished), -near[t["key"]], t["key"])
        for t in tours
        if fits(t, filters)
    ]
    return [key for _, _, key in sorted(rows)]


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True)) / (math.hypot(*a) * math.hypot(*b))


def percentile(values: Sequence[float], share: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)] if ordered else math.nan


def out_of(right: Sequence[bool]) -> str:
    return f"{sum(right)}/{len(right)} ({sum(right) / len(right):.0%})" if right else "-"


def by_kind(searches: Sequence[Search], right: Sequence[bool]) -> list[str]:
    kinds = ("english", "typing_mistakes", "arabic")
    parts = [[r for s, r in zip(searches, right, strict=True) if s["kind"] == k] for k in kinds]
    return [out_of(right), *map(out_of, parts)]


def packed(vector: Sequence[float]) -> str:
    """With 2 bytes for each number, as the database keeps them. `unpacked` reads it."""
    return base64.b64encode(struct.pack(f"<{len(vector)}e", *vector)).decode()


def unpacked(text: str) -> list[float]:
    data = base64.b64decode(text)
    return list(struct.unpack(f"<{len(data) // 2}e", data))


class Usage:
    def __init__(self) -> None:
        self.tokens: dict[str, list[int]] = defaultdict(lambda: [0, 0])

    def __call__(self, model: str, tokens_in: int, tokens_out: int) -> None:
        self.tokens[model][0] += tokens_in
        self.tokens[model][1] += tokens_out

    def neurons(self, model: Model) -> float:
        tokens_in, tokens_out = self.tokens[model.name]
        return (tokens_in * model.neurons_in + tokens_out * model.neurons_out) / 1_000_000


def client() -> ResilientClient:
    # Its own breaker would hide how often a model really fails.
    return ResilientClient(
        "workers-ai", timeout=TIMEOUT, breaker=CircuitBreaker.disabled(), max_concurrency=AT_ONCE
    )


def chosen(name: str, variable: str) -> bool:
    wanted = [w.strip() for w in os.environ.get(variable, "").split(",") if w.strip()]
    return not wanted or any(w in name for w in wanted)


async def ask_reader(
    reader: WorkersAIReader, searches: Sequence[Search], today: date
) -> list[dict[str, Any]]:
    slots = asyncio.Semaphore(AT_ONCE)

    async def one(search: Search) -> dict[str, Any]:
        async with slots:
            started = time.perf_counter()
            try:
                raw = await reader.read(search["sentence"], FILTERS, today)
            except AIBudgetSpent:
                raise
            except AIUnavailable as exc:
                return {"error": str(exc), "seconds": round(time.perf_counter() - started, 3)}
            return {"raw": raw, "seconds": round(time.perf_counter() - started, 3)}

    return list(await asyncio.gather(*map(one, searches)))


async def compare() -> tuple[str, dict[str, Any]]:
    account, token = os.environ["CLOUDFLARE_ACCOUNT_ID"], os.environ["CLOUDFLARE_AI_TOKEN"]
    tours: list[Tour] = json.loads((DATA / "tours.json").read_text("utf-8"))
    file = json.loads((DATA / "searches.json").read_text("utf-8"))
    searches: list[Search] = file["searches"]
    today, resolve = date.fromisoformat(file["today"]), Names(tours).resolve
    usage = Usage()
    answers: dict[str, Any] = {"readers": {}, "embedders": {}}
    lines = ["## Reading the sentence", "",
             "| Model | All right | English | Typing mistakes | Arabic | Neurons each "
             "| Middle time | 95th percentile | Failed |",
             "|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    wrong: list[str] = []
    readings: dict[str, list[Reading]] = {}

    def judge(name: str, got: list[Reading], cost: Sequence[str]) -> None:
        readings[name] = got
        right = [reading_is_right(g, s["filters"]) for g, s in zip(got, searches, strict=True)]
        lines.append(f"| {' | '.join([name, *by_kind(searches, right), *cost])} |")
        for g, s, ok in zip(got, searches, right, strict=True):
            if not ok:
                wrong.append(f"- {name}: {s['sentence']}\n  - want `{s['filters']}`"
                             f"\n  - got `{g.filters}`")  # fmt: skip

    rules = [
        await read_by_rules(s["sentence"], FILTERS, resolve, today, IGNORED_WORDS) for s in searches
    ]
    judge("rules only", rules, ["0", "0", "0", "0"])
    http = client()
    for model in READERS:
        if not chosen(model.name, "READERS"):
            continue
        reader = WorkersAIReader(
            http, account, token, model, examples=EXAMPLES, on_usage=usage, seconds=TIMEOUT
        )
        said = await ask_reader(reader, searches, today)
        answers["readers"][model.name] = {
            s["sentence"]: a for s, a in zip(searches, said, strict=True)
        }
        failed = Counter(a["error"] for a in said if "error" in a)
        got = [
            await checked(a.get("raw"), s["sentence"], FILTERS, resolve, today)
            for a, s in zip(said, searches, strict=True)
        ]
        seconds = [a["seconds"] for a in said]
        judge(model.name, got, [
            f"{usage.neurons(model) / len(searches):.1f}", f"{percentile(seconds, 0.5):.2f} s",
            f"{percentile(seconds, 0.95):.2f} s",
            ", ".join(f"{n}x {error}" for error, n in failed.items()) or "0",
        ])  # fmt: skip

    lines += ["", "## Finding a right tour in the first 5, by meaning only", "",
              "| Model | Filters | First place | In the first 5 | English | Typing mistakes "
              "| Arabic | Neurons for 60 tours | Middle time | 95th percentile |",
              "|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    answerable = [i for i, s in enumerate(searches) if s["right"]]
    kept = [searches[i] for i in answerable]
    closeness: list[str] = []
    for model, dimensions in EMBEDDERS:
        if not chosen(model.name, "EMBEDDERS"):
            continue
        embedder = WorkersAIEmbedder(
            http, account, token, model, dimensions, on_usage=usage, seconds=TIMEOUT
        )
        texts = [text_of(t) for t in tours]
        try:
            vectors: list[list[float]] = []
            for i in range(0, len(texts), BATCH):
                vectors += await embedder.embed(texts[i : i + BATCH], query=False)
            questions, seconds = [], []
            for s in searches:
                started = time.perf_counter()
                questions += await embedder.embed([s["sentence"]], query=True)
                seconds.append(time.perf_counter() - started)
        except AIBudgetSpent:
            raise
        except AIUnavailable as exc:
            lines.append(f"| {model.name} | failed: {exc} | | | | | | | | |")
            continue
        answers["embedders"][model.name] = {
            "tours": {t["key"]: packed(v) for t, v in zip(tours, vectors, strict=True)},
            "searches": {
                s["sentence"]: packed(v) for s, v in zip(searches, questions, strict=True)
            },
        }
        near = [
            {t["key"]: cosine(q, v) for t, v in zip(tours, vectors, strict=True)} for q in questions
        ]
        spent = usage.neurons(model)
        if not spent:  # it does not report its tokens: about 4 characters each
            spent = sum(map(len, texts)) / 4 * model.neurons_in / 1_000_000
        cost = [f"{spent:.1f}", f"{percentile(seconds, 0.5):.2f} s",
                f"{percentile(seconds, 0.95):.2f} s"]  # fmt: skip
        filters: dict[str, list[Mapping[str, Any]]] = {
            "none": [{} for _ in searches],
            "the right ones": [s["filters"] for s in searches],
        }
        filters |= {f"as read: {name}": [g.filters for g in got] for name, got in readings.items()}
        for name, used in filters.items():
            order = [ranked(tours, near[i], used[i]) for i in answerable]
            first, found = (
                [found_in_first(o, s["right"], n) for o, s in zip(order, kept, strict=True)]
                for n in (1, 5)
            )
            row = [model.name, name, out_of(first), *by_kind(kept, found), *cost]
            lines.append(f"| {' | '.join(row)} |")
            if name == "the right ones":
                closeness += [f"- {model.name} misses: {s['sentence']}"
                              for s, ok in zip(kept, found, strict=True) if not ok]  # fmt: skip
        best_right = [max(near[i][k] for k in searches[i]["right"]) for i in answerable]
        best_wrong = [max(near[i].values()) for i, s in enumerate(searches) if not s["right"]]
        closeness.append(f"- {model.name}: a right tour's closeness is {min(best_right):.2f} to "
                         f"{max(best_right):.2f}; the nearest tour of a search without an answer "
                         f"{min(best_wrong):.2f} to {max(best_wrong):.2f}")  # fmt: skip

    lines += ["", "## Closeness and misses", "", *closeness, "", "## Read wrongly", "", *wrong]
    return "\n".join(lines) + "\n", answers


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    results, said = asyncio.run(compare())
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "answers.json").write_text(
        json.dumps(said, ensure_ascii=False, indent=1) + "\n", "utf-8"
    )
    (folder / "results.md").write_text(results, "utf-8")
    print(results)
    # Also in the log, for whoever can't open the file: `grep -o 'ANSWERS .*' | cut -d' ' -f2 |
    # base64 -d | gunzip` gives answers.json.
    whole = base64.b64encode(gzip.compress(json.dumps(said, ensure_ascii=False).encode())).decode()
    for i in range(0, len(whole), LOG_LINE):
        print("ANSWERS", whole[i : i + LOG_LINE])
