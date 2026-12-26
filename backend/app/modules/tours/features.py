"""The answers about a tour's features. No answer is not a "no": the provider hasn't said."""

from collections.abc import Collection, Mapping

from sqlalchemy import ColumnElement, and_, exists, func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.tours.models import Tour, TourFeature
from app.tour_features import FEATURE_KEYS, FEATURES


def answers(tour: Tour) -> dict[str, bool]:
    """In the order of the list. An answer about a feature that is gone from it is left out."""
    given = {f.feature: f.offered for f in tour.features}
    return {f.key: given[f.key] for f in FEATURES if f.key in given}


async def save_answers(
    session: AsyncSession, tour: Tour, new: Mapping[str, bool]
) -> dict[str, list[bool | None]]:
    """Replace all answers, and return the old and the new one of each that changed. The caller
    has loaded the tour with its lock, so that two requests can't mix their answers.

    An answer about a feature that this version doesn't know stays: a newer version may run
    beside it."""
    old = {f.feature: f for f in tour.features if f.feature in FEATURE_KEYS}
    changes: dict[str, list[bool | None]] = {}
    for key in (f.key for f in FEATURES):
        row, offered = old.get(key), new.get(key)
        before = row.offered if row is not None else None
        if before == offered:
            continue
        changes[key] = [before, offered]
        if row is None:
            assert offered is not None
            tour.features.append(TourFeature(feature=key, offered=offered))
        elif offered is None:
            tour.features.remove(row)
        else:
            row.offered = offered
    await session.flush()
    return changes


def _answered(feature: str, offered: bool) -> ColumnElement[bool]:
    return exists().where(
        TourFeature.tour_id == Tour.id,
        TourFeature.feature == feature,
        TourFeature.offered.is_(offered),
    )


def confirmed(features: Collection[str]) -> ColumnElement[bool]:
    """The provider said yes to every one of them."""
    return and_(true(), *(_answered(f, True) for f in dict.fromkeys(features)))


def not_refused(features: Collection[str]) -> ColumnElement[bool]:
    """The provider said no to none of them."""
    return and_(true(), *(~_answered(f, False) for f in dict.fromkeys(features)))


def confirmed_count(features: Collection[str]) -> ColumnElement[int]:
    """To how many of them the provider said yes."""
    return (
        select(func.count())
        .where(
            TourFeature.tour_id == Tour.id,
            TourFeature.feature.in_(features),
            TourFeature.offered.is_(True),
        )
        .correlate(Tour)
        .scalar_subquery()
    )
