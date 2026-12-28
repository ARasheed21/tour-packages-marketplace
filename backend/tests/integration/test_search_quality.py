"""Is the search good enough to be shown? 50 searches over 60 invented tours, whose right answers
were written down before any model was asked. The models' real answers are saved beside them."""

import json
from collections.abc import Sequence
from datetime import UTC, date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utc_today
from app.core.slugs import slugify
from app.integrations.search import SEARCH_CONFIG, TourSource
from app.models_registry import SEARCH_TABLES
from app.modules.catalog.models import Category, Destination
from app.modules.tours import browse
from app.modules.tours.browse import TourBrowser
from app.modules.tours.models import TourFeature, TourStatus
from app.modules.tours.schemas import TourSearch
from app.search.answers import Answers
from app.search.budget import Budget
from app.search.indexing import Index
from app.search.quality import found_in_first, reading_is_right
from app.search.service import AI, Found, Search
from app.search.types import Filter
from app.search_config import DIMENSIONS, EMBEDDERS, READER
from scripts.search_quality import fits, unpacked
from tests.factories import make_provider, make_tour, make_tour_date

Sessions = async_sessionmaker[AsyncSession]
DATA = Path(__file__).parents[1] / "search_quality"
TOURS: list[dict[str, Any]] = json.loads((DATA / "tours.json").read_text("utf-8"))
_FILE = json.loads((DATA / "searches.json").read_text("utf-8"))
SEARCHES: list[dict[str, Any]] = _FILE["searches"]
NOW = datetime.combine(date.fromisoformat(_FILE["today"]), time(12), UTC)
_ANSWERS: dict[str, Any] = json.loads((DATA / "answers.json").read_text("utf-8"))
READ = _ANSWERS["readers"][READER.name]
NUMBERS = _ANSWERS["embedders"][EMBEDDERS[0].name]
ENTRIES = SEARCH_TABLES.entries


class SavedReader:
    model = READER

    async def read(self, sentence: str, filters: Sequence[Filter], today: date) -> dict[str, Any]:
        raw: dict[str, Any] = READ[sentence]["raw"]
        return raw

    def neurons(self, sentence: str, filters: Sequence[Filter], today: date) -> float:
        return 9.0


class SavedEmbedder:
    model = EMBEDDERS[0]
    dimensions = DIMENSIONS

    async def embed(self, texts: Sequence[str], *, query: bool) -> list[list[float]]:
        return [unpacked(NUMBERS["searches"][text]) for text in texts]


async def fill(sessions: Sessions) -> dict[str, str]:
    """The invented tours in the real tables and the index. Returns the key of each id."""
    keys = {}
    async with sessions() as s:
        provider = await make_provider(s)
        places = {n: Destination(name=n, slug=slugify(n), country_code="EG")
                  for n in {t["destination"] for t in TOURS}}  # fmt: skip
        kinds = {n: Category(name=n, slug=slugify(n)) for n in {t["category"] for t in TOURS}}
        s.add_all([*places.values(), *kinds.values()])
        await s.flush()
        for t in TOURS:
            tour = await make_tour(
                s, provider, status=TourStatus.published, with_image=False, title=t["title"],
                destination=places[t["destination"]], category=kinds[t["category"]],
                short_description="", description=t["text"], included_items=t["included"],
                duration_days=t["days"], price_per_person=Decimal(str(t["price"])),
                max_group_size=t["group"],
            )  # fmt: skip
            for month in t["months"]:
                day = date.fromisoformat(f"{month}-20")
                await make_tour_date(s, tour, days_from_now=(day - utc_today()).days)
            s.add_all(TourFeature(tour_id=tour.id, feature=k, offered=v)
                      for k, v in t["features"].items())  # fmt: skip
            keys[str(tour.id)] = t["key"]
        await s.flush()
        await Index(TourSource(), SEARCH_TABLES, EMBEDDERS).mark(s, list(keys))
        for doc_id, key in keys.items():
            vector = unpacked(NUMBERS["tours"][key])
            await s.execute(
                update(ENTRIES).where(ENTRIES.c.doc_id == doc_id).values(embedding=vector)
            )
        await s.commit()
    return keys


def share(right: Sequence[bool]) -> float:
    return sum(right) / len(right)


async def test_the_search_is_good_enough(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(browse, "utc_now", lambda: NOW)  # the invented dates are in 2027
    keys = await fill(sessions)
    by_key = {t["key"]: t for t in TOURS}
    answerable = [i for i, s in enumerate(SEARCHES) if s["right"]]

    async def run(ai: AI | None) -> list[Found]:
        budget = Budget(sessions, SEARCH_TABLES, 9_000, 10_000, lambda: NOW)
        # The version keeps the answers of one run from the other.
        answers = Answers(sessions, SEARCH_TABLES, (READER, EMBEDDERS[0]), f"with ai: {ai}")
        search = Search(sessions, TourSource(), SEARCH_TABLES, SEARCH_CONFIG, answers, budget, ai,
                        lambda: NOW)  # fmt: skip
        return [await search.sentence(s["sentence"]) for s in SEARCHES]

    def found_right(ranked: Sequence[Sequence[str]], n: int = 5) -> float:
        lists = [[keys[i] for i in ids] for ids in ranked]
        return share([found_in_first(lists[i], SEARCHES[i]["right"], n) for i in answerable])

    full = await run(AI(SavedReader(), SavedEmbedder()))
    words_only = await run(None)
    async with sessions() as s:
        lists = [await TourBrowser(s).search(TourSearch(q=x["sentence"][:100])) for x in SEARCHES]
    todays_list = [[str(tour.id) for tour in tours] for tours, _ in lists]

    in_five, by_words = found_right([f.ids for f in full]), found_right([f.ids for f in words_only])
    read = share(
        [reading_is_right(f.reading, s["filters"]) for f, s in zip(full, SEARCHES, strict=True)]
    )
    print(f"in the first 5: today's list {found_right(todays_list):.0%}, words {by_words:.0%}, "
          f"full {in_five:.0%} (first place {found_right([f.ids for f in full], 1):.0%}); "
          f"read right {read:.0%}")  # fmt: skip
    assert {f.mode for f in full} == {"full"}
    assert {f.mode for f in words_only} <= {"full", "words_only"}
    assert in_five >= 0.8
    assert read >= 0.9
    assert in_five > by_words > found_right(todays_list)
    for found in (*full, *words_only):
        assert all(fits(by_key[keys[i]], found.reading.filters) for i in found.ids)
