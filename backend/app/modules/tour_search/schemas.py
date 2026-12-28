from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from pydantic import AfterValidator, Field, StringConstraints, model_validator

from app.core.schemas import ResponseModel, reject_nul
from app.modules.tours.schemas import (
    FeatureKeys,
    TourCardOut,
    TourFilters,
)

_Typed = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=200), AfterValidator(reject_nul)
]


class TourQuestion(TourFilters):
    """Either a sentence, or what an earlier answer understood after the visitor changed it."""

    q: Annotated[
        _Typed | None,
        Field(
            description="What the visitor is looking for, in their own words: `a desert trip "
            "under $200 with hotel pickup`. The filters that it holds are in `understood`. "
            "Filters that are sent beside it win over those, and features are added to them."
        ),
    ] = None
    words: Annotated[
        _Typed | None,
        Field(
            description="`understood.words` of an earlier answer, sent with the filters that are "
            "left. Nothing is read from it, so a filter that was removed stays away. Not together "
            "with `q`."
        ),
    ] = None
    features: Annotated[
        FeatureKeys,
        Field(
            description="Wished for. Tours whose provider said no are left out. Those that have "
            "the most of them come first, and `not_confirmed` lists what a provider hasn't "
            "answered. The keys are in `GET /tour-features`."
        ),
    ] = []

    @model_validator(mode="after")
    def _one_of_them(self) -> Self:
        if self.q and self.words:
            raise ValueError("send q or words, not both")
        return self


class FoundTourOut(TourCardOut):
    not_confirmed: list[str] = Field(
        default=[], description="Wished-for features that the provider hasn't answered."
    )


class UnderstoodOut(ResponseModel):
    """The filters that were used, by the names they have in the request."""

    destination: str | None = None
    category: str | None = None
    min_price: Decimal | None = None
    max_price: Decimal | None = None
    min_duration: int | None = None
    max_duration: int | None = None
    group_size: int | None = None
    min_rating: float | None = None
    month: str | None = None
    features: list[str] = []
    words: str = Field(description="What else was looked for in the tours' texts.")
    ignored: list[str] = Field(
        default=[],
        description="Filters whose number was not used, such as a price in another currency "
        "than US dollars.",
    )


class TourSearchAnswer(ResponseModel):
    items: list[FoundTourOut] = Field(description="At most 50, best first.")
    understood: UnderstoodOut
    mode: Literal["full", "no_reading", "words_only"] = Field(
        description="`full`: with all the help that was needed. `no_reading`: simple rules read "
        "the sentence. `words_only`: the tours were compared by their words, not by meaning."
    )
    closest_only: bool = Field(
        description="Nothing matched well. The tours are the closest ones there are."
    )


def filters_of(params: TourFilters) -> dict[str, Any]:
    """Those that were sent."""
    sent = params.model_dump(exclude={"q", "words"}, exclude_none=True)
    return {name: value for name, value in sent.items() if value != []}


class NotFoundOut(ResponseModel):
    sentence: str
    searches: int = Field(description="How often, since it was first typed.")


class SearchReportOut(ResponseModel):
    days: int
    searches: int
    without_ai: int = Field(description="Those where the AI did not help, though it was needed.")
    found_nothing: int = Field(description="No tour, or only the closest ones.")
    neurons_today: float = Field(description="Used of the AI's allowance since 00:00 UTC.")
    neurons_per_day: int
    not_found: list[NotFoundOut] = Field(
        description="The 20 most frequent sentences whose last search found nothing. Sentences "
        "are kept for 30 days, and those with an email address or phone number not at all."
    )
