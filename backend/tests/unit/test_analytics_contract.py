"""What a project may declare for the analytics service (N§6.1, N§8)."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import UUID

import pytest
from pydantic import Field, StringConstraints, ValidationError, create_model

from app.analytics_config import ANALYTICS
from app.contracts.analytics import (
    AnalyticsConfig,
    Buckets,
    DemandSpec,
    EventProps,
    EventSpec,
    Figure,
    FunnelStep,
    Price,
    RollupSpec,
    check_props,
)
from tests.fixtures.shop_analytics import SHOP_CONFIG


class Colour(StrEnum):
    red = "red"


class Seen(EventProps):
    price: Price
    count: int = 1


class Facts(EventProps):
    price: Price
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]


def _model(kind: Any) -> type[EventProps]:
    return create_model("Props", __base__=EventProps, value=(kind, ...))


def test_props_forbid_extra_fields() -> None:
    with pytest.raises(ValidationError):
        Seen.model_validate({"price": "1.00", "note": "hello"})


@pytest.mark.parametrize(
    "kind",
    [
        int,
        bool,
        Decimal,
        date,
        UUID,
        Colour,
        Literal["a", "b"],
        Price,
        int | None,
        Annotated[str, Field(pattern=r"^[a-z0-9-]+$")],
        Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")],
        Annotated[str, Field(pattern=r"^[a-z]+$")] | None,
    ],
)
def test_props_that_cannot_hold_typed_text(kind: Any) -> None:
    check_props(_model(kind))


@pytest.mark.parametrize(
    "kind",
    [
        str,
        str | None,
        Any,
        list[str],
        dict[str, int],
        Annotated[str, Field(max_length=20)],
        Annotated[str, Field(pattern=r"^.*$")],
        Annotated[str, Field(pattern=r"^[^<>]+$")],
        Annotated[str, Field(pattern=r"[a-z]")],  # matches anywhere
        Annotated[str, Field(pattern=r"^[A-Za-z ]+$")],
    ],
)
def test_props_that_could_hold_typed_text_are_refused(kind: Any) -> None:
    with pytest.raises(ValueError, match="strict pattern"):
        EventSpec("seen_it", "web", _model(kind))


@pytest.mark.parametrize("name", ["", "ab", "Seen", "seen-it", "seen2", "a" * 41, "seen it"])
def test_event_names(name: str) -> None:
    with pytest.raises(ValueError, match="valid event name"):
        EventSpec(name, "web")


def test_item_and_shown_must_be_properties_of_a_subject_event() -> None:
    with pytest.raises(ValueError, match="no property"):
        EventSpec("seen_it", "web", Seen, subject=True, item="missing")
    with pytest.raises(ValueError, match="need a subject"):
        EventSpec("seen_it", "web", Seen, shown=("price",))


@pytest.mark.parametrize("dim", ["", "Price", "a;b", "x'--", "a" * 41])
def test_dimension_names(dim: str) -> None:
    with pytest.raises(ValueError, match="valid dimension name"):
        RollupSpec("total", events=("seen_it",), dims=(dim,))


def test_money_is_never_added_without_its_currency() -> None:
    with pytest.raises(ValueError, match="currency"):
        RollupSpec("total", events=("seen_it",), dims=("price",), value="price")


@pytest.mark.parametrize(
    ("rollup", "problem"),
    [
        (RollupSpec("total", events=("other",)), "unknown events other"),
        (RollupSpec("total", events=("seen_it",), dims=("size",)), "no event has size"),
        (RollupSpec("total", events=("page_seen",), by="owner"), "needs a subject"),
        (RollupSpec("total", events=("page_seen",), dims=("currency",)), "no event has currency"),
    ],
)
def test_a_total_must_fit_the_events(rollup: RollupSpec, problem: str) -> None:
    events = (EventSpec("seen_it", "web", Seen, subject=True), EventSpec("page_seen", "web"))
    with pytest.raises(ValueError, match=problem):
        AnalyticsConfig(events=events, rollups=(rollup,), facts=Facts)


def test_two_events_cannot_share_a_name() -> None:
    with pytest.raises(ValueError, match="same name"):
        AnalyticsConfig(events=(EventSpec("seen_it", "web"),) * 2, rollups=())


def test_bucket_labels() -> None:
    labels = [label for _, _, label in Buckets("days", (0, 1, 4, 10)).labels()]
    assert labels == ["0", "1-3", "4-9", "10+"]
    with pytest.raises(ValueError, match="rise"):
        Buckets("days", (3, 1))


def test_prices_have_two_decimals() -> None:
    assert str(Seen(price=Decimal("50")).price) == "50.00"
    with pytest.raises(ValidationError):
        Seen(price=Decimal("1.234"))


def test_the_marketplace_buckets_are_those_of_the_design() -> None:
    labels = {n: [label for *_, label in b.labels()] for n, b in ANALYTICS.buckets.items()}
    assert labels == {
        "lead": ["0-1", "2-3", "4-7", "8-14", "15-30", "31-60", "61-90", "91+"],
        "seats": ["0", "1-3", "4-9", "10+"],
        "group": ["1", "2", "3-4", "5-8", "9+"],
    }


def test_reports_must_fit_the_totals() -> None:
    reports = SHOP_CONFIG.reports
    assert reports is not None
    server = Figure("orders", "order_placed", "visits")
    cases: list[tuple[dict[str, Any], str]] = [
        ({"owner": "products"}, "not a total of the right kind"),
        ({"site": "missing"}, "not a total of the right kind"),
        ({"value": "orders"}, "not a total of the right kind"),
        ({"traffic": "prices"}, "not a total of the right kind"),
        ({"funnel": ()}, "needs steps"),
        ({"funnel": (FunnelStep("order_placed"),)}, "from the browser"),
        ({"funnel": (FunnelStep("looked_for"),)}, "doesn't count looked_for"),
        ({"owner_figures": (server,)}, "belong to no visit"),
        ({"demand": DemandSpec("searches", ("price",), ("found", "false"))}, "right kind"),
    ]
    for change, problem in cases:
        with pytest.raises(ValueError, match=problem):
            replace(SHOP_CONFIG, reports=replace(reports, **change))
