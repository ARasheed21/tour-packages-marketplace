"""Notification texts (spec D§8.2): every template renders, and nothing renders half-filled."""

import tomllib
from pathlib import Path
from typing import Any

import pytest
from jinja2.exceptions import SecurityError, UndefinedError

from app.contracts.notifications import Channel
from app.main import NOTIFICATION_CONFIG
from app.modules.notifications.templates import (
    TemplateConfigError,
    TemplateError,
    TemplateRegistry,
    UnknownTemplate,
    format_date,
    format_local_time,
    format_money,
)

TEMPLATES = NOTIFICATION_CONFIG / "templates"
SAMPLES_FILE = Path(__file__).resolve().parents[1] / "fixtures" / "notification_samples.toml"
SITE = {"site_url": "https://tours.example"}


def _samples() -> dict[str, dict[str, Any]]:
    raw = tomllib.loads(SAMPLES_FILE.read_text(encoding="utf-8"))
    shared = {"booking_": raw.pop("_booking"), "payout_": raw.pop("_payout")}
    return {
        name: {**next((s for start, s in shared.items() if name.startswith(start)), {}), **values}
        for name, values in raw.items()
    }


SAMPLES = _samples()
REGISTRY = TemplateRegistry.load(TEMPLATES)


def test_every_template_has_sample_data() -> None:
    assert set(SAMPLES) == REGISTRY.types


@pytest.mark.parametrize("type_", sorted(SAMPLES))
def test_every_template_renders_with_its_sample_data(type_: str) -> None:
    rendered = REGISTRY.render(type_, "en", SAMPLES[type_] | SITE)
    assert rendered.title and rendered.body
    if Channel.email not in REGISTRY.get(type_).channels:
        assert rendered.subject is None and rendered.email_body is None
        return
    assert rendered.link and rendered.link.startswith("/")
    assert rendered.subject and "\n" not in rendered.subject
    assert rendered.email_body and f"https://tours.example{rendered.link}" in rendered.email_body
    assert "\n\n\n" not in rendered.email_body


def test_the_wording_carries_over_from_the_old_emails() -> None:
    accepted = REGISTRY.render("booking_accepted", "en", SAMPLES["booking_accepted"] | SITE)
    assert accepted.subject == "Your booking request was accepted"
    assert "Starts: Sun 20 Dec 2026, 09:00 (Cairo time)" in (accepted.email_body or "")
    assert "Message: Meet at the gate." in (accepted.email_body or "")
    provider = SAMPLES["booking_cancelled"] | {"recipient_role": "provider"} | SITE
    cancelled = REGISTRY.render("booking_cancelled", "en", provider)
    assert cancelled.subject == "A booking was cancelled"
    assert "The places are free again." in (cancelled.email_body or "")
    assert cancelled.link == f"/provider/bookings/{provider['booking_id']}"


@pytest.mark.parametrize("type_", ["booking_cancelled", "booking_no_show"])
def test_the_penalty_is_named_when_it_is_known(type_: str) -> None:
    def body(**penalty: Any) -> str:
        rendered = REGISTRY.render(type_, "en", SAMPLES[type_] | penalty | SITE)
        assert rendered.email_body and "\n\n\n" not in rendered.email_body
        return rendered.email_body

    due = body(penalty_percent=50, penalty_amount="1200.50")
    assert (
        "Penalty under the cancellation policy: USD 1,200.50 (50%)."
        " Nothing is charged on the website." in due
    )
    paid = body(penalty_percent=50, penalty_amount="1200.50", paid_online=True)
    assert "USD 1,200.50 (50%)." in paid and "Nothing is charged" not in paid
    assert "cancellation policy: none." in body(penalty_percent=0, penalty_amount="0.00")
    assert "Penalty" not in body(penalty_percent=None, penalty_amount=None)
    assert "Penalty" not in body()  # queued by the version before


@pytest.mark.parametrize("type_", ["booking_cancelled", "booking_cancelled_confirmation"])
def test_a_cancellation_says_what_goes_back(type_: str) -> None:
    def body(**data: Any) -> str:
        data = SAMPLES[type_] | {"recipient_role": "traveler"} | data | SITE
        rendered = REGISTRY.render(type_, "en", data)
        assert rendered.email_body and "\n\n\n" not in rendered.email_body
        return rendered.email_body

    half = {"penalty_percent": 50, "penalty_amount": "65.00", "paid_online": True}
    text = body(**half, refund_amount="3250.00", refund_currency="EGP")
    assert "We return EGP 3,250.00 to the card or wallet you paid with." in text
    all_kept = half | {"penalty_percent": 100}
    assert "nothing goes back" in body(**all_kept, refund_amount=None, refund_currency=None)
    # Queued by the version before, which didn't know the amount.
    assert "What is left of your payment goes back to you." in body(**half)
    assert "goes back" not in body(paid_online=False)


@pytest.mark.parametrize(
    ("reason", "words"),
    [("paid_late", "already closed"), ("paid_twice", "paid twice"), ("admin", "Our team gives")],
)
def test_a_refund_says_why(reason: str, words: str) -> None:
    data = SAMPLES["booking_refund_started"] | {"refund_reason": reason} | SITE
    rendered = REGISTRY.render("booking_refund_started", "en", data)
    assert words in (rendered.email_body or "") and "EGP 6,500.00" in (rendered.email_body or "")


@pytest.mark.parametrize(
    ("cause", "words"),
    [
        ("provider", "Message: Fully booked."),
        ("no_answer", "did not answer"),
        ("provider_unavailable", "no longer available"),
    ],
)
def test_a_rejection_words_its_cause(cause: str, words: str) -> None:
    note = {
        "provider": "Fully booked.",
        "no_answer": "The provider did not answer within 48 hours, so this request was closed.",
        "provider_unavailable": "This provider is no longer available, so it was closed.",
    }[cause]
    data = SAMPLES["booking_rejected"] | {"cause": cause, "note": note} | SITE
    rendered = REGISTRY.render("booking_rejected", "en", data)
    assert rendered.subject == "Your booking request was not accepted"
    assert words in (rendered.email_body or "")


@pytest.mark.parametrize(
    ("reason", "traveler_words", "provider_words"),
    [
        ("no_answer", "did not answer your booking request in time", "You did not answer in time"),
        ("date_passed", "The tour started before the provider answered", "started before you"),
    ],
)
def test_an_expiry_words_its_reason(reason: str, traveler_words: str, provider_words: str) -> None:
    data = SAMPLES["booking_expired"] | {"reason": reason} | SITE
    rendered = REGISTRY.render("booking_expired", "en", data)
    assert rendered.subject == "Your booking request expired"
    assert traveler_words in (rendered.email_body or "")
    data = SAMPLES["booking_expired_provider"] | {"reason": reason} | SITE
    rendered = REGISTRY.render("booking_expired_provider", "en", data)
    assert rendered.email_body is None  # the provider hears in the app only
    assert provider_words in rendered.body
    assert "Pat" not in rendered.body  # never the traveler's name


def test_times_show_where_the_tour_is() -> None:
    rendered = REGISTRY.render("booking_accepted", "en", SAMPLES["booking_accepted"] | SITE)
    assert "Starts: Sun 20 Dec 2026, 09:00 (Cairo time)" in (rendered.email_body or "")
    assert "Sun 20 Dec 2026, 09:00 (Cairo time)" in rendered.body


@pytest.mark.parametrize("name", ["booking_accepted", "booking_created", "tour_date_approaching"])
def test_events_from_before_start_times_still_render(name: str) -> None:
    data = SAMPLES[name] | {"starts_at": None, "time_zone": None} | SITE
    rendered = REGISTRY.render(name, "en", data)
    assert "20 December 2026" in (rendered.email_body or "")


def test_a_moved_start_says_both_times() -> None:
    rendered = REGISTRY.render("tour_time_changed", "en", SAMPLES["tour_time_changed"] | SITE)
    assert "New start: Sun 20 Dec 2026, 10:30 (Cairo time)" in (rendered.email_body or "")
    assert "Before: Sun 20 Dec 2026, 09:00 (Cairo time)" in (rendered.email_body or "")


def test_local_time_wants_an_instant_and_a_zone() -> None:
    assert format_local_time("2027-01-03T07:00:00+00:00", "Africa/Cairo") == (
        "Sun 3 Jan 2027, 09:00 (Cairo time)"
    )
    assert format_local_time("2027-07-04T13:00:00Z", "America/New_York").endswith(
        "09:00 (New York time)"
    )
    for value, zone in (("2027-01-03T07:00:00", "UTC"), ("2027-01-03T07:00:00Z", "Mars/Base")):
        with pytest.raises(ValueError):
            format_local_time(value, zone)


def test_a_missing_variable_names_the_part_and_sends_nothing() -> None:
    data = {k: v for k, v in SAMPLES["booking_accepted"].items() if k != "note"} | SITE
    with pytest.raises(TemplateError) as caught:
        REGISTRY.render("booking_accepted", "en", data)
    assert caught.value.where == "booking_accepted.email.body"
    assert str(caught.value) == "booking_accepted.email.body"  # no data in it
    assert isinstance(caught.value.__cause__, UndefinedError)


def test_the_sandbox_refuses_internals(tmp_path: Path) -> None:
    (tmp_path / "sneaky.en.toml").write_text(
        'category = "bookings"\nchannels = ["in_app"]\n'
        '[in_app]\ntitle = "{{ \'\'.__class__.__mro__ }}"\nbody = "x"\n',
        encoding="utf-8",
    )
    registry = TemplateRegistry.load(tmp_path)
    with pytest.raises(TemplateError) as caught:
        registry.render("sneaky", "en", {})
    assert isinstance(caught.value.__cause__, SecurityError)


def test_an_unknown_locale_falls_back_to_english() -> None:
    data = SAMPLES["tour_approved"] | SITE
    assert REGISTRY.render("tour_approved", "fr", data) == REGISTRY.render(
        "tour_approved", "en", data
    )
    with pytest.raises(UnknownTemplate):
        REGISTRY.get("no_such_type")


@pytest.mark.parametrize(
    ("text", "complaint"),
    [
        (
            'category = "bookings"\nchannels = ["in_app"]\n[in_app]\ntitle = "{{ x"\nbody = "y"\n',
            "",
        ),
        ('category = "nope"\nchannels = ["in_app"]\n[in_app]\ntitle = "x"\nbody = "y"\n', ""),
        (
            'category = "tours"\nchannels = ["in_app", "email"]\n'
            '[in_app]\ntitle = "x"\nbody = "y"\n',
            "no [email]",
        ),
        ('category = "tours"\nchannels = ["in_app"]\n[in_app]\ntitle = "x"\n', "needs"),
    ],
)
def test_a_broken_template_file_stops_the_load_and_is_named(
    tmp_path: Path, text: str, complaint: str
) -> None:
    (tmp_path / "broken.en.toml").write_text(text, encoding="utf-8")
    with pytest.raises(TemplateConfigError, match="broken.en.toml") as caught:
        TemplateRegistry.load(tmp_path)
    assert complaint in str(caught.value)


def test_variables_lists_what_the_data_must_hold() -> None:
    variables = REGISTRY.variables("booking_accepted")
    assert {"tour_title", "note", "tour_date", "booking_id"} <= variables
    assert not {"site_url", "link"} & variables


def test_filters() -> None:
    assert format_date("2026-12-07") == "7 December 2026"
    assert format_money("150") == "USD 150.00"
    assert format_money("1500.5") == "USD 1,500.50"
