"""The two lists of a search, by words and by meaning, and what may be in them."""

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.search import TourSource
from app.models_registry import SEARCH_TABLES
from app.modules.catalog.models import CatalogStatus, Category, Destination
from app.modules.tours.models import Tour, TourFeature, TourStatus
from app.modules.users.models import ApprovalStatus, ProviderProfile
from app.search.indexing import Index
from app.search.lists import allowed_only, by_meaning, by_words
from app.search.types import Hit
from app.search_config import DIMENSIONS, EMBEDDERS
from tests.factories import make_provider, make_tour, make_tour_date

ENTRIES = SEARCH_TABLES.entries
MODEL = EMBEDDERS[0]
SOURCE = TourSource()


def direction(*numbers: float) -> list[float]:
    return [*numbers, *([0.0] * (DIMENSIONS - len(numbers)))]


async def add(
    session: AsyncSession,
    title: str = "Desert camp",
    vector: Sequence[float] = (1.0, 0.0),
    features: Mapping[str, bool] | None = None,
    **fields: Any,
) -> Tour:
    values = {"status": TourStatus.published, "with_image": False} | fields
    tour = await make_tour(session, await make_provider(session), title=title, **values)
    for key, offered in (features or {}).items():
        session.add(TourFeature(tour_id=tour.id, feature=key, offered=offered))
    await session.flush()
    await Index(SOURCE, SEARCH_TABLES, [MODEL]).mark(session, [str(tour.id)])
    await session.execute(
        update(ENTRIES).where(ENTRIES.c.doc_id == str(tour.id)).values(embedding=direction(*vector))
    )
    return tour


async def words(
    session: AsyncSession, asked: str, filters: Mapping[str, Any] | None = None
) -> list[Hit]:
    return await by_words(session, SOURCE, SEARCH_TABLES, MODEL, asked, filters or {})


async def meaning(
    session: AsyncSession, filters: Mapping[str, Any] | None = None, *vector: float
) -> list[Hit]:
    asked = direction(*(vector or (1.0, 0.0)))
    return await by_meaning(session, SOURCE, SEARCH_TABLES, MODEL, asked, filters or {}, 0.6)


async def all_three(session: AsyncSession, filters: Mapping[str, Any]) -> list[set[str]]:
    lists = (
        await words(session, "desert", filters),
        await meaning(session, filters),
        await allowed_only(session, SOURCE, filters),
    )
    return [{hit.doc_id for hit in found} for found in lists]


def only(*tours: Tour) -> list[set[str]]:
    return [{str(t.id) for t in tours}] * 3


async def test_what_nobody_may_see_is_gone_while_it_is_still_in_the_index(
    db_session: AsyncSession,
) -> None:
    kept, hidden, suspended = [await add(db_session) for _ in range(3)]
    assert await all_three(db_session, {}) == only(kept, hidden, suspended)
    hidden.status = TourStatus.hidden
    await db_session.execute(
        update(ProviderProfile)
        .where(ProviderProfile.id == suspended.provider_id)
        .values(approval_status=ApprovalStatus.suspended)
    )
    await db_session.flush()
    assert await all_three(db_session, {}) == only(kept)
    assert len((await db_session.execute(select(ENTRIES))).all()) == 3


async def test_every_filter_reads_the_live_tables(db_session: AsyncSession) -> None:
    place = Destination(name="Siwa", slug="siwa", country_code="EG")
    kind = Category(name="Adventure", slug="adventure")
    db_session.add_all([place, kind])
    await db_session.flush()
    right = await add(
        db_session, price_per_person=Decimal(200), duration_days=3, max_group_size=8,
        average_rating=Decimal("4.5"), destination=place, category=kind,
    )  # fmt: skip
    await add(
        db_session, price_per_person=Decimal(250), duration_days=5, max_group_size=3,
        average_rating=Decimal("3.0"),
    )  # fmt: skip
    await add(
        db_session, price_per_person=Decimal(100), duration_days=1, max_group_size=2,
        average_rating=Decimal("2.0"),
    )  # fmt: skip
    for filters in (
        {"max_price": 200, "min_price": 150},
        {"max_price": 200.004, "min_price": 199.999},  # more places than money has
        {"min_days": 2, "max_days": 3},
        {"group_size": 8},
        {"min_rating": 4},
        {"destination": "siwa"},
        {"category": "adventure"},
    ):
        assert await all_three(db_session, filters) == only(right), filters


async def test_in_a_month_the_price_of_its_dates_counts(db_session: AsyncSession) -> None:
    cheap_date, dear_date = [await add(db_session, price_per_person=Decimal(200)) for _ in range(2)]
    first = await make_tour_date(db_session, cheap_date, price_per_person=Decimal(90))
    await make_tour_date(db_session, dear_date)
    filters = {"month": f"{first.date:%Y-%m}", "max_price": 100}
    assert await all_three(db_session, filters) == only(cheap_date)


async def test_an_unanswered_feature_stays_and_a_no_goes(db_session: AsyncSession) -> None:
    both = await add(db_session, features={"hotel_pickup": True, "pets_allowed": True})
    one = await add(db_session, features={"hotel_pickup": True})
    silent = await add(db_session)
    await add(db_session, features={"hotel_pickup": True, "pets_allowed": False})
    filters = {"features": ["hotel_pickup", "pets_allowed"]}
    assert await all_three(db_session, filters) == only(both, one, silent)
    for hits in (
        await words(db_session, "desert", filters),
        await meaning(db_session, filters),
        await allowed_only(db_session, SOURCE, filters),
    ):
        preferred = {hit.doc_id: hit.preferred for hit in hits}
        assert preferred == {str(both.id): 2, str(one.id): 1, str(silent.id): 0}


@pytest.mark.parametrize("asked", ["", "the of and", "😀 🐪", "...", "'", "\\"])
async def test_nothing_to_look_for_finds_nothing(db_session: AsyncSession, asked: str) -> None:
    await add(db_session)
    assert await words(db_session, asked) == []


@pytest.mark.parametrize(
    "asked",
    ["desert' | 'x", "desert & !camp", "desert:*", "desert <-> (", "de'sert desert", "\\' desert",
     "a.com/x?a=1&b='2' desert", "\x00desert\x00", "desert " * 28],
)  # fmt: skip
async def test_signs_of_the_query_language_are_harmless(
    db_session: AsyncSession, asked: str
) -> None:
    tour = await add(db_session)
    assert [hit.doc_id for hit in await words(db_session, asked)] == [str(tour.id)]


async def test_any_word_is_enough_and_more_words_are_better(db_session: AsyncSession) -> None:
    one = await add(db_session, "Desert drive")
    both = await add(db_session, "Desert camps under the stars")
    await add(db_session, "Museum")
    found = await words(db_session, "a camp in the desert with flamingos")
    assert [hit.doc_id for hit in found] == [str(both.id), str(one.id)]


async def test_the_nearest_first(db_session: AsyncSession) -> None:
    far = await add(db_session, vector=(0.0, 1.0))
    near = await add(db_session, vector=(2.0, 0.0))  # its length doesn't matter
    middle = await add(db_session, vector=(1.0, 1.0))
    found = await meaning(db_session)
    assert [hit.doc_id for hit in found] == [str(t.id) for t in (near, middle, far)]
    assert [round(hit.score, 2) for hit in found] == [1.0, 0.71, 0.0]


async def test_an_entry_without_numbers_is_found_by_its_words(db_session: AsyncSession) -> None:
    tour = await add(db_session)
    await db_session.execute(update(ENTRIES).values(embedding=None))
    assert [hit.doc_id for hit in await words(db_session, "desert")] == [str(tour.id)]
    assert await meaning(db_session) == []


async def test_a_tour_of_three_parts_is_there_once_with_its_best(db_session: AsyncSession) -> None:
    tour = await add(db_session, description="desert " * 500)
    parts = (await db_session.execute(select(ENTRIES.c.part))).scalars().all()
    assert len(parts) == 3
    await db_session.execute(
        update(ENTRIES).where(ENTRIES.c.part != 1).values(embedding=direction(0.0, 1.0))
    )
    (hit,) = await meaning(db_session)
    assert (hit.doc_id, round(hit.score, 2)) == (str(tour.id), 1.0)
    assert len(await words(db_session, "desert")) == 1


async def test_only_the_entries_of_this_model_and_collection(db_session: AsyncSession) -> None:
    await add(db_session)
    for change in ({"model": "another"}, {"collection": "hotels"}):
        async with db_session.begin_nested() as changed:
            await db_session.execute(update(ENTRIES).values(change))
            assert await words(db_session, "desert") == []
            assert await meaning(db_session) == []
            await changed.rollback()


async def test_equal_ones_keep_their_order_and_the_limit_holds(db_session: AsyncSession) -> None:
    tours = [await add(db_session) for _ in range(5)]
    in_order = sorted(str(t.id) for t in tours)
    assert [h.doc_id for h in await words(db_session, "desert")] == in_order
    assert [h.doc_id for h in await meaning(db_session)] == in_order
    few = await by_words(db_session, SOURCE, SEARCH_TABLES, MODEL, "desert", {}, limit=2)
    assert [h.doc_id for h in few] == in_order[:2]
    assert len(await allowed_only(db_session, SOURCE, {}, limit=2)) == 2


async def test_without_words_the_newest_come_first(db_session: AsyncSession) -> None:
    tours = [await add(db_session) for _ in range(3)]
    found = await allowed_only(db_session, SOURCE, {})
    assert [hit.doc_id for hit in found] == [str(t.id) for t in reversed(tours)]


async def test_a_confirmed_feature_is_not_cut_off_by_the_limit(db_session: AsyncSession) -> None:
    confirmed = await add(db_session, "Desert and much else", (1, 0.5), {"hotel_pickup": True})
    for _ in range(4):
        await add(db_session)  # newer, better matches, and unanswered
    asked, wish = (SOURCE, SEARCH_TABLES, MODEL), {"features": ["hotel_pickup"]}
    with_words = await by_words(db_session, *asked, "desert camp", wish, limit=2)
    near = await by_meaning(db_session, *asked, direction(1, 0), wish, 0.6, limit=2)
    # Each list is still ordered by how well it matches: the ranks count when lists are merged.
    assert [hit.preferred for hit in with_words] == [hit.preferred for hit in near] == [0, 1]
    only_filters = await allowed_only(db_session, SOURCE, wish, limit=2)
    assert only_filters[0].doc_id == str(confirmed.id)


async def test_a_far_tour_takes_no_place_from_a_near_one(db_session: AsyncSession) -> None:
    near = await add(db_session)
    for _ in range(3):
        await add(db_session, "Museum", (0, 1), {"hotel_pickup": True})
    wish = {"features": ["hotel_pickup"]}
    found = await by_meaning(
        db_session, SOURCE, SEARCH_TABLES, MODEL, direction(1, 0), wish, 0.6, limit=2
    )
    assert found[0].doc_id == str(near.id)


# --- the project's own names ------------------------------------------------------------------


@pytest.fixture
async def names(db_session: AsyncSession) -> Any:
    for name, status in (
        ("Marrakech", "active"), ("Sharm El Sheikh", "active"), ("Hurghada", "active"),
        ("Rome", "active"), ("Luxor", "active"), ("Paris", "active"), ("Tanta", "inactive"),
        ("Alexandria", "active"),
    ):  # fmt: skip
        db_session.add(Destination(name=name, slug=name.lower().replace(" ", "-"),
                                   country_code="EG", status=CatalogStatus(status)))  # fmt: skip
    db_session.add(Destination(name="Alexandria", slug="alexandria-us", country_code="US"))
    db_session.add(Category(name="Food & Drink", slug="food-and-drink"))
    db_session.add(Category(name="Water Sports", slug="water-sports"))
    await db_session.flush()
    return await SOURCE.resolver(db_session)


@pytest.mark.parametrize(
    "name, asked, key",
    [
        ("destination", "Marrakech", "marrakech"),
        ("destination", "Marrakesh", "marrakech"),
        ("destination", "marakesh", "marrakech"),
        ("destination", "hurgada", "hurghada"),
        ("destination", "Sharm el-Sheikh", "sharm-el-sheikh"),
        ("destination", "sharm el shiekh", "sharm-el-sheikh"),
        ("destination", "rome", "rome"),
        ("destination", "home", None),
        ("destination", "parks", None),  # too short to guess: a real word
        ("destination", "luxury", None),
        ("destination", "Tanta", None),  # not in use
        ("destination", "Alexandria", None),  # two places: neither is chosen
        ("destination", "Atlantis", None),
        ("destination", "", None),
        ("category", "food and drink", "food-and-drink"),
        ("category", "water-sports", "water-sports"),
        ("category", "Marrakech", None),
        ("language", "Marrakech", None),
    ],
)
async def test_names_are_found_in_other_spellings(
    names: Any, name: str, asked: str, key: str | None
) -> None:
    assert await names(name, asked) == key
