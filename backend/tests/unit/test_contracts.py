import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from pydantic import BaseModel

from app.contracts.events import (
    EVENT_TYPES,
    BookingSummary,
    Envelope,
    Recipient,
    UnknownEvent,
    parse_data,
)


def _recipient() -> dict[str, Any]:
    return {"user_id": str(uuid4()), "email": "a@example.com", "name": "A"}


def _booking() -> dict[str, Any]:
    return {
        "booking_id": str(uuid4()),
        "tour_id": str(uuid4()),
        "tour_title": "Desert",
        "tour_date": "2027-01-02",
        "travelers": 2,
        "total_price": "150.00",
    }


def _sample(model: type[BaseModel]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, field in model.model_fields.items():
        ann = str(field.annotation)
        if name in {"provider", "traveler"}:
            out[name] = _recipient()
        elif name == "booking":
            out[name] = _booking()
        elif name == "cause":
            out[name] = "provider"
        elif name in {"cancelled_by", "marked_by", "completed_by"} or name == "refund_reason":
            out[name] = "admin"
        elif name == "audience":
            out[name] = "all"
        elif name == "reason" and "Literal" in ann:
            out[name] = "no_answer"
        elif name in {"note", "reason"}:
            out[name] = None
        elif name.endswith("_at") or name in {"pay_until", "paused_until"}:
            out[name] = "2027-01-02T07:00:00Z"
        elif name in {"starts_on", "transfer_date"}:
            out[name] = "2027-01-02"
        elif name in {"seats_before", "bookings"}:
            out[name] = 8
        elif name == "penalty_percent":
            out[name] = 50
        elif name in {"paid_online", "test"}:
            out[name] = True
        elif name in {"penalty_amount", "paid_amount", "refund_amount", "payout_total"}:
            out[name] = "75.00"
        elif name == "rating":
            out[name] = 5
        elif name.endswith("_id"):
            out[name] = str(uuid4())
        else:
            assert "str" in ann, name
            out[name] = "x"
    return out


def test_catalogue_has_twenty_seven_events() -> None:
    assert len(EVENT_TYPES) == 27


@pytest.mark.parametrize("name", sorted(EVENT_TYPES))
def test_every_event_round_trips_through_json(name: str) -> None:
    model = EVENT_TYPES[name]
    obj = model.model_validate(_sample(model))
    again = model.model_validate_json(obj.model_dump_json())
    assert again == obj


def test_total_price_serialises_as_string() -> None:
    summary = BookingSummary.model_validate(_booking())
    assert json.loads(summary.model_dump_json())["total_price"] == "150.00"
    assert summary.total_price == Decimal("150.00")


def test_recipient_locale_defaults_to_en() -> None:
    assert Recipient.model_validate(_recipient()).locale == "en"


def _envelope(type_: str, data: dict[str, Any], version: int = 1) -> Envelope:
    return Envelope(
        id=uuid4(),
        type=type_,
        version=version,
        occurred_at=datetime.now(UTC),
        actor_id=None,
        correlation_id=None,
        dedupe_key=None,
        data=data,
    )


def test_parse_data_returns_the_typed_model() -> None:
    model = EVENT_TYPES["BookingAccepted"]
    parsed = parse_data(_envelope("BookingAccepted", _sample(model)))
    assert isinstance(parsed, model)


def test_parse_data_rejects_unknown_type_and_version() -> None:
    with pytest.raises(UnknownEvent):
        parse_data(_envelope("Nope", {}))
    model = EVENT_TYPES["ProviderApproved"]
    with pytest.raises(UnknownEvent):
        parse_data(_envelope("ProviderApproved", _sample(model), version=2))
