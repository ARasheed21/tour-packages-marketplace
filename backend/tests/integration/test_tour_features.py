"""What providers answer about a tour, and what a filter finds in the answers."""

from collections.abc import Collection

import pytest
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.tours.features import (
    answers,
    confirmed,
    confirmed_count,
    not_refused,
    save_answers,
)
from app.modules.tours.models import Tour, TourFeature
from app.modules.tours.repository import TourRepository
from app.modules.users.models import User
from app.tour_features import FEATURE_KEYS, FEATURES
from tests.factories import make_provider, make_tour

PICKUP, PETS, FAMILY = "hotel_pickup", "pets_allowed", "family_friendly"


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session)


async def _tour(session: AsyncSession, provider: User, **given: bool) -> Tour:
    tour = await make_tour(session, provider, with_image=False)
    session.add_all(TourFeature(tour_id=tour.id, feature=k, offered=v) for k, v in given.items())
    await session.flush()
    return tour


async def _locked(session: AsyncSession, tour: Tour) -> Tour:
    found = await TourRepository(session).get(tour.id, for_update=True)
    assert found is not None
    return found


async def _found(session: AsyncSession, condition: ColumnElement[bool]) -> set[object]:
    return set(await session.scalars(select(Tour.id).where(condition)))


def test_keys_are_unique_and_fit_the_column() -> None:
    assert len(FEATURES) == 15 == len(FEATURE_KEYS)
    assert all(len(f.key) <= 40 for f in FEATURES)
    assert len({f.label for f in FEATURES}) == 15


def test_every_group_stands_together() -> None:
    """The website draws a group where its first feature is."""
    groups = [f.group for f in FEATURES]
    assert groups == sorted(groups, key=groups.index)


async def test_only_the_given_answers_change(db_session: AsyncSession, provider: User) -> None:
    tour = await _locked(db_session, await _tour(db_session, provider))
    await save_answers(db_session, tour, {PICKUP: True, PETS: False})
    assert answers(await _locked(db_session, tour)) == {PICKUP: True, PETS: False}
    await save_answers(db_session, tour, {PICKUP: False})
    assert answers(await _locked(db_session, tour)) == {PICKUP: False, PETS: False}
    await save_answers(db_session, tour, {PICKUP: None, FAMILY: None})
    assert answers(await _locked(db_session, tour)) == {PETS: False}


async def test_saving_returns_only_what_changed(db_session: AsyncSession, provider: User) -> None:
    given = {PICKUP: True, PETS: False, FAMILY: True}
    tour = await _locked(db_session, await _tour(db_session, provider, **given))
    changes = await save_answers(
        db_session, tour, {PICKUP: False, PETS: None, FAMILY: True, "private_tour": True}
    )
    assert changes == {PICKUP: [True, False], PETS: [False, None], "private_tour": [None, True]}
    assert await save_answers(db_session, tour, answers(tour)) == {}


async def test_answers_come_in_the_order_of_the_list(
    db_session: AsyncSession, provider: User
) -> None:
    tour = await _locked(db_session, await _tour(db_session, provider))
    await save_answers(db_session, tour, {f.key: True for f in reversed(FEATURES)})
    assert list(answers(await _locked(db_session, tour))) == [f.key for f in FEATURES]


async def test_an_answer_for_a_retired_feature_is_ignored(
    db_session: AsyncSession, provider: User
) -> None:
    """And left alone: it may belong to a newer version that runs beside this one."""
    tour = await _locked(db_session, await _tour(db_session, provider, old_one=True))
    assert answers(tour) == {}
    assert await save_answers(db_session, tour, {}) == {}
    kept = await db_session.scalar(
        select(TourFeature.offered).where(TourFeature.tour_id == tour.id)
    )
    assert kept is True


@pytest.mark.parametrize(
    ("features", "wanted"),
    [([PICKUP], True), ([PICKUP, FAMILY], False), ([PETS], False), ([PICKUP, PICKUP], True)],
)
async def test_confirmed_needs_every_feature(
    db_session: AsyncSession, provider: User, features: Collection[str], wanted: bool
) -> None:
    tour = await _tour(db_session, provider, **{PICKUP: True, PETS: False})
    assert (tour.id in await _found(db_session, confirmed(features))) is wanted


async def test_many_features_find_the_same_as_few(db_session: AsyncSession, provider: User) -> None:
    """More than a handful are looked up in another way."""
    keys = [f.key for f in FEATURES]
    every = await _tour(db_session, provider, **dict.fromkeys(keys, True))
    one_no = await _tour(db_session, provider, **(dict.fromkeys(keys, True) | {keys[0]: False}))
    one_missing = await _tour(db_session, provider, **dict.fromkeys(keys[1:], True))
    for n in range(1, len(keys) + 1):
        assert await _found(db_session, confirmed(keys[:n] * 2)) == {every.id}
        rest = await _found(db_session, confirmed(keys[-n:])) - {every.id}
        assert rest == (set() if n == len(keys) else {one_no.id, one_missing.id})


async def test_not_refused_keeps_the_unanswered(db_session: AsyncSession, provider: User) -> None:
    yes = await _tour(db_session, provider, **{PICKUP: True})
    unanswered = await _tour(db_session, provider, **{PETS: False})
    no = await _tour(db_session, provider, **{PICKUP: False})
    assert await _found(db_session, not_refused([PICKUP])) == {yes.id, unanswered.id}
    assert await _found(db_session, not_refused([PICKUP, PETS])) == {yes.id}
    for nothing_asked in (confirmed([]), not_refused([])):
        assert await _found(db_session, nothing_asked) == {yes.id, unanswered.id, no.id}


async def test_the_confirmed_ones_are_counted(db_session: AsyncSession, provider: User) -> None:
    tour = await _tour(db_session, provider, **{PICKUP: True, PETS: False, FAMILY: True})
    other = await _tour(db_session, provider)

    async def count(of: Tour, *features: str) -> int | None:
        stmt = select(confirmed_count(features)).select_from(Tour).where(Tour.id == of.id)
        return await db_session.scalar(stmt)

    assert await count(tour, PICKUP, PETS, "private_tour") == 1
    assert await count(tour, PICKUP, FAMILY) == 2
    assert await count(other, PICKUP) == 0
    assert await count(tour) == 0


async def test_deleting_a_tour_deletes_its_answers(
    db_session: AsyncSession, provider: User
) -> None:
    for loaded in (False, True):
        tour = await _tour(db_session, provider, **{PICKUP: True})
        await db_session.delete(await _locked(db_session, tour) if loaded else tour)
        await db_session.flush()
        assert await db_session.scalar(select(func.count()).select_from(TourFeature)) == 0
