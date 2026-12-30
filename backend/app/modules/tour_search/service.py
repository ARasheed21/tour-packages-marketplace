"""Tours for a sentence: the search core finds the ids, and the tours module makes the cards."""

from collections.abc import Awaitable, Callable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.integrations.search import list_filters, sentence_filters
from app.modules.media.api import MediaContext
from app.modules.tour_search.schemas import (
    FoundTourOut,
    TourQuestion,
    TourSearchAnswer,
    UnderstoodOut,
    filters_of,
)
from app.modules.tours.browse import TourBrowser
from app.modules.tours.features import answers
from app.modules.tours.photos import build_cards
from app.modules.tours.pricing import with_different_prices
from app.modules.tours.schemas import TourCardOut
from app.search.service import Search


async def find_tours(
    search: Search,
    question: TourQuestion,
    session: AsyncSession,
    media: MediaContext,
    may_use_ai: Callable[[], Awaitable[bool]],
) -> TourSearchAnswer:
    given = sentence_filters(filters_of(question))
    if question.q:
        found = await search.sentence(question.q, given, may_use_ai=may_use_ai)
    else:
        found = await search.exact(question.words or "", given, may_use_ai=may_use_ai)
    # From here on the session is used. Before, it would hold a connection while the AI answers.
    # A tour that was hidden in between is left out.
    tours = await TourBrowser(session).by_ids([UUID(i) for i in found.ids])
    cards = await build_cards(TourCardOut, session, media, tours)
    different = await with_different_prices(session, [t.id for t in tours], utc_now())
    wished = found.reading.filters.get("features", [])
    items = []
    for card, tour in zip(cards, tours, strict=True):
        card.prices_differ = card.id in different
        answered = answers(tour)
        not_confirmed = [key for key in wished if key not in answered]
        items.append(FoundTourOut(**dict(card), not_confirmed=not_confirmed))
    return TourSearchAnswer(
        items=items,
        understood=UnderstoodOut(
            **list_filters(found.reading.filters),
            words=found.reading.words,
            ignored=list(found.reading.ignored),
        ),
        mode=found.mode,
        closest_only=found.closest_only,
    )
