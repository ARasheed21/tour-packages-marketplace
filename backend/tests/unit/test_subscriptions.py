"""Who hears about which event (spec D§8.3)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

import pytest
from pydantic import BaseModel

from app.contracts.events import (
    EVENT_TYPES,
    BookingAcceptedData,
    BookingCancelledData,
    BookingCreatedData,
    BookingRejectedData,
    BookingSummary,
    Envelope,
    Recipient,
    TourApprovedData,
    TourDateApproachingData,
)
from app.contracts.notifications import Channel
from app.main import NOTIFICATION_CONFIG
from app.modules.notifications.subscriptions import SubscriptionConfigError, Subscriptions
from app.modules.notifications.templates import TemplateRegistry

REGISTRY = TemplateRegistry.load(NOTIFICATION_CONFIG / "templates")
SUBSCRIPTIONS = Subscriptions.load(
    NOTIFICATION_CONFIG / "subscriptions.toml", REGISTRY, EVENT_TYPES
)
TRAVELER = Recipient(user_id=uuid4(), email="mona@example.com", name="Mona")
PROVIDER = Recipient(user_id=uuid4(), email="owner@example.com", name="Nile Tours")
ADMIN = uuid4()
SUMMARY = BookingSummary(
    booking_id=uuid4(),
    tour_id=uuid4(),
    tour_title="Nile Cruise",
    tour_date=date(2026, 12, 20),
    travelers=2,
    total_price=Decimal("300.00"),
)


def _envelope(data: BaseModel, actor: UUID | None) -> Envelope:
    name = next(k for k, v in EVENT_TYPES.items() if v is type(data))
    return Envelope(
        id=uuid4(),
        type=name,
        occurred_at=datetime.now(UTC),
        actor_id=actor,
        correlation_id=None,
        dedupe_key=None,
        data=data.model_dump(mode="json"),
    )


def _who(data: BaseModel, actor: UUID | None) -> list[str]:
    return [r.recipient_id for r in SUBSCRIPTIONS.requests_for(_envelope(data, actor))]


def _cancelled(by: Literal["traveler", "provider", "admin", "system"]) -> BookingCancelledData:
    return BookingCancelledData(
        booking=SUMMARY, reason=None, cancelled_by=by, traveler=TRAVELER, provider=PROVIDER
    )


T, P = str(TRAVELER.user_id), str(PROVIDER.user_id)


def test_a_traveler_who_cancels_gets_a_receipt_and_the_provider_is_told() -> None:
    requests = SUBSCRIPTIONS.requests_for(_envelope(_cancelled("traveler"), TRAVELER.user_id))
    assert [(r.recipient_id, r.type) for r in requests] == [
        (P, "booking_cancelled"),
        (T, "booking_cancelled_confirmation"),
    ]


def test_only_a_rule_that_says_so_tells_people_about_their_own_action() -> None:
    receipts = [rule for rule in SUBSCRIPTIONS.rules if rule.to_actor]
    assert [rule.template for rule in receipts] == [
        "payout_details_changed",
        "booking_cancelled_confirmation",
    ]


def test_an_admin_cancellation_tells_both_traveler_first() -> None:
    assert _who(_cancelled("admin"), ADMIN) == [T, P]


def test_a_system_cancellation_tells_only_the_provider() -> None:
    assert _who(_cancelled("system"), ADMIN) == [P]


def test_a_rejection_tells_only_the_traveler() -> None:
    data = BookingRejectedData(
        booking=SUMMARY, note="Full", cause="provider", traveler=TRAVELER, provider=PROVIDER
    )
    assert _who(data, PROVIDER.user_id) == [T]


def test_expiry_has_no_actor_and_tells_the_traveler() -> None:
    data = BookingRejectedData(
        booking=SUMMARY, note="x", cause="no_answer", traveler=TRAVELER, provider=PROVIDER
    )
    assert _who(data, None) == [T]


def test_a_request_tells_the_provider_without_the_travelers_details() -> None:
    [request] = SUBSCRIPTIONS.requests_for(
        _envelope(BookingCreatedData(booking=SUMMARY, provider=PROVIDER), TRAVELER.user_id)
    )
    assert request.recipient_id == P
    assert request.recipient is not None and request.recipient.email == PROVIDER.email
    assert "mona" not in str(request.data).lower()


def test_the_request_carries_flat_data_and_a_stable_key() -> None:
    data = BookingAcceptedData(booking=SUMMARY, note="Hi", traveler=TRAVELER, provider=PROVIDER)
    envelope = _envelope(data, PROVIDER.user_id)
    [request] = SUBSCRIPTIONS.requests_for(envelope)
    assert request.type == "booking_accepted"
    assert request.idempotency_key == f"evt:{envelope.id}:booking_accepted:{T}"
    assert request.source_event_id == envelope.id
    assert request.data["tour_title"] == "Nile Cruise"
    assert request.data["tour_date"] == "2026-12-20"
    assert request.data["event_type"] == "BookingAccepted"
    assert request.data["recipient"] == {"name": "Mona", "locale": "en"}
    assert "traveler" not in request.data and "provider" not in request.data
    assert "owner@example.com" not in str(request.data)


def test_events_without_rules_ask_for_nothing() -> None:
    assert SUBSCRIPTIONS.requests_for(
        _envelope(TourApprovedData(tour_id=uuid4(), tour_title="x", provider=PROVIDER), None)
    )  # has a rule
    assert Subscriptions([]).requests_for(_envelope(_cancelled("admin"), ADMIN)) == []


def test_a_date_reminder_tells_both_but_emails_only_the_traveler() -> None:
    data = TourDateApproachingData(
        booking=SUMMARY, starts_on=SUMMARY.tour_date, traveler=TRAVELER, provider=PROVIDER
    )
    traveler, provider = SUBSCRIPTIONS.requests_for(_envelope(data, None))
    assert (traveler.recipient_id, traveler.channels) == (T, None)
    assert (provider.recipient_id, provider.channels) == (P, [Channel.in_app])


RULE = '[[rule]]\nevent = "{event}"\ntemplate = "{template}"\nrecipient = "{recipient}"\n'


@pytest.mark.parametrize(
    ("values", "complaint"),
    [
        ({"event": "Nope", "template": "booking_accepted", "recipient": "traveler"}, "event"),
        ({"event": "BookingAccepted", "template": "nope", "recipient": "traveler"}, "template"),
        (
            {"event": "BookingCreated", "template": "booking_created", "recipient": "traveler"},
            "recipient",
        ),
        (
            {"event": "BookingCreated", "template": "booking_created", "recipient": "booking"},
            "recipient",
        ),
    ],
)
def test_a_bad_rule_stops_the_load_and_is_named(
    tmp_path: Path, values: dict[str, Any], complaint: str
) -> None:
    path = tmp_path / "subscriptions.toml"
    path.write_text(RULE.format(**values), encoding="utf-8")
    with pytest.raises(SubscriptionConfigError, match="rule 1") as caught:
        Subscriptions.load(path, REGISTRY, EVENT_TYPES)
    assert complaint in str(caught.value)
