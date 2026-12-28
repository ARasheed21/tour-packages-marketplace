"""What the AI said about a sentence is kept, so that the same one costs nothing again."""

import asyncio
from datetime import date
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models_registry import SEARCH_TABLES
from app.search.answers import Answers, Saved, may_be_kept
from app.search.types import Model
from app.search_config import DIMENSIONS

Sessions = async_sessionmaker[AsyncSession]
ANSWERS = SEARCH_TABLES.answers
TODAY = date(2027, 1, 10)
VECTOR = [0.5] * DIMENSIONS
READING = {"max_price": 200, "words": "desert"}


def answers(sessions: Sessions, reader: str = "r", embedder: str = "e", version: str = "1") -> Any:
    models = (Model(reader, 1), Model(embedder, 1))
    return Answers(sessions, SEARCH_TABLES, models, version)


async def rows(sessions: Sessions) -> list[Any]:
    async with sessions() as s:
        return list((await s.execute(select(ANSWERS))).all())


async def test_a_sentence_is_known_again_however_it_is_typed(sessions: Sessions) -> None:
    kept = answers(sessions)
    assert await kept.get("Desert, under $200", TODAY) == Saved()
    await kept.save("Desert, under $200", TODAY, reading=READING, vector=VECTOR)
    assert await kept.get("  desert,  UNDER $200 ", TODAY) == Saved(READING, VECTOR)
    assert await kept.get("desert, under $300", TODAY) == Saved()


async def test_what_comes_later_is_added(sessions: Sessions) -> None:
    kept = answers(sessions)
    await kept.save("desert", TODAY, vector=VECTOR)
    assert await kept.get("desert", TODAY) == Saved(None, VECTOR)
    await kept.save("desert", TODAY, reading=READING)
    assert await kept.get("desert", TODAY) == Saved(READING, VECTOR)


async def test_an_empty_answer_is_an_answer(sessions: Sessions) -> None:
    kept = answers(sessions)
    await kept.save("something nice", TODAY, reading={})
    assert await kept.get("something nice", TODAY) == Saved({}, None)


async def test_another_month_model_or_version_asks_again(sessions: Sessions) -> None:
    """ "Next month" means something else then."""
    await answers(sessions).save("next month", TODAY, reading=READING)
    assert await answers(sessions).get("next month", date(2027, 1, 31)) == Saved(READING)
    assert await answers(sessions).get("next month", date(2027, 2, 1)) == Saved()
    for changed in ({"reader": "x"}, {"embedder": "x"}, {"version": "2"}):
        assert await answers(sessions, **changed).get("next month", TODAY) == Saved()


async def test_two_saves_at_once_keep_one_row(sessions: Sessions) -> None:
    kept = answers(sessions)
    await asyncio.gather(
        *(kept.save("desert", TODAY, reading=READING) for _ in range(4)),
        *(kept.save("desert", TODAY, vector=VECTOR) for _ in range(4)),
    )
    assert len(await rows(sessions)) == 1
    assert await kept.get("desert", TODAY) == Saved(READING, VECTOR)


async def test_uses_are_counted(sessions: Sessions) -> None:
    kept = answers(sessions)
    await kept.save("desert", TODAY, reading=READING)
    await kept.used("desert", TODAY, 3)
    await kept.used("desert", TODAY, 0)
    await kept.used("never saved", TODAY, 0)
    (row,) = await rows(sessions)
    assert (row.hits, row.results, row.sentence) == (2, 0, "desert")
    assert row.last_used_at > row.created_at


@pytest.mark.parametrize(
    "sentence, kept",
    [
        ("desert tour under $200", True),
        ("5,000 EGP for 4 people in 03/2027", True),
        ("between $1000 and $2000", True),
        ("call me at 01001234567", False),
        ("call me at +20 100 123 4567", False),
        ("call me at 0100-123-4567", False),
        ("اتصل بي ٠١٠٠١٢٣٤٥٦٧", False),
        ("write to sara@example.com", False),
    ],
)
async def test_an_address_or_a_phone_number_is_never_kept(
    sessions: Sessions, sentence: str, kept: bool
) -> None:
    assert may_be_kept(sentence) is kept
    await answers(sessions).save(sentence, TODAY, reading=READING)
    assert len(await rows(sessions)) == kept


async def test_an_answer_the_database_cannot_hold_is_not_an_error(sessions: Sessions) -> None:
    kept = answers(sessions)
    await kept.save("desert", TODAY, reading={"words": "a\x00\ud800b"})
    assert await kept.get("desert", TODAY) == Saved({"words": "ab"})
