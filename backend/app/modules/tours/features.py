"""The answers about a tour's features. No answer is not a "no": the provider hasn't said."""

from collections.abc import Collection, Mapping

from sqlalchemy import ColumnElement, and_, exists, func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.tours.models import Tour, TourFeature
from app.tour_features import FEATURES

# Up to here one look per feature and tour is fastest. The time to plan them grows with the
# square of their number, so above it all tours with the features are collected once.
_LOOK_ONE_BY_ONE = 4


def answers(tour: Tour) -> dict[str, bool]:
    """In the order of the list. An answer about a feature that is gone from it is left out."""
    given = {f.feature: f.offered for f in tour.features}
    return {f.key: given[f.key] for f in FEATURES if f.key in given}


async def save_answers(
    session: AsyncSession, tour: Tour, new: Mapping[str, bool | None]
) -> dict[str, list[bool | None]]:
    """Change the given answers, where None takes one back, and return the old and the new one of
    each that changed. The others stay: someone may have given them on another device, or a newer
    version that runs beside this one. The caller has loaded the tour with its lock, so that two
    requests can't mix their answers."""
    old = {f.feature: f for f in tour.features}
    changes: dict[str, list[bool | None]] = {}
    for key, offered in new.items():
        row = old.get(key)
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


def confirmed(features: Collection[str]) -> ColumnElement[bool]:
    """The provider said yes to every one of them."""
    wanted = set(features)
    if len(wanted) > _LOOK_ONE_BY_ONE:
        return Tour.id.in_(
            select(TourFeature.tour_id)
            .where(TourFeature.feature.in_(wanted), TourFeature.offered.is_(True))
            .group_by(TourFeature.tour_id)
            .having(func.count() == len(wanted))
        )
    return and_(
        true(),
        *(
            exists().where(
                TourFeature.tour_id == Tour.id,
                TourFeature.feature == feature,
                TourFeature.offered.is_(True),
            )
            for feature in sorted(wanted)
        ),
    )


def not_refused(features: Collection[str]) -> ColumnElement[bool]:
    """The provider said no to none of them."""
    return ~exists().where(
        TourFeature.tour_id == Tour.id,
        TourFeature.feature.in_(features),
        TourFeature.offered.is_(False),
    )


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
