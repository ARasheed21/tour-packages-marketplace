import datetime as dt
from decimal import Decimal

import httpx
import pytest

from app.gateway import ResilientClient, RetryPolicy
from app.modules.payments.models import ExchangeRate
from app.modules.payments.rates import OpenExchangeRates, convert, jumps, usable

ANSWER = (
    '{"result":"success","base_code":"USD","time_last_update_unix":1798070551,'
    '"rates":{"USD":1,"EGP":48.123456789}}'
)


def _rates(text: str, status: int = 200) -> OpenExchangeRates:
    transport = httpx.MockTransport(lambda _: httpx.Response(status, text=text))
    retry = RetryPolicy(attempts=1)
    return OpenExchangeRates(
        ResilientClient("rates", timeout=1.0, retry=retry, transport=transport)
    )


@pytest.mark.parametrize(
    ("cents", "rate", "piastres"),
    [
        (15000, "48.12345678", 721852),
        (1, "0.5", 1),  # half a piastre goes up
        (1, "0.4999", 0),
        (10_000_000_000, "48.12345678", 481_234_567_800),
    ],
)
def test_convert_rounds_half_up_to_whole_piastres(cents: int, rate: str, piastres: int) -> None:
    assert convert(cents, Decimal(rate)) == piastres


def test_a_jump_is_more_than_a_fifth_of_the_last_rate() -> None:
    last = Decimal(50)
    assert not jumps(Decimal(60), last) and not jumps(Decimal(40), last)
    assert jumps(Decimal("60.01"), last) and jumps(Decimal("39.99"), last)


def test_a_rate_works_for_three_days() -> None:
    now = dt.datetime(2026, 12, 22, 23, 59, tzinfo=dt.UTC)
    assert usable(ExchangeRate(day=dt.date(2026, 12, 19)), now)
    assert not usable(ExchangeRate(day=dt.date(2026, 12, 18)), now)
    assert not usable(None, now)


async def test_the_service_answer_is_read_without_floats() -> None:
    found = await _rates(ANSWER).fetch("USD", "EGP")
    assert (found.rate, found.day) == (Decimal("48.12345679"), dt.date(2026, 12, 24))


@pytest.mark.parametrize(
    "text",
    [
        "<html>",
        "[]",
        "{}",
        ANSWER.replace("success", "error"),
        ANSWER.replace('"base_code":"USD"', '"base_code":"EUR"'),
        ANSWER.replace("48.123456789", "0"),
        ANSWER.replace("48.123456789", "-1"),
        ANSWER.replace("48.123456789", "null"),
        ANSWER.replace("48.123456789", '"NaN"'),
        ANSWER.replace("EGP", "SAR"),
        ANSWER.replace("1798070551", "99999999999999999"),
    ],
)
async def test_any_other_answer_is_an_error(text: str) -> None:
    with pytest.raises(ValueError):
        await _rates(text).fetch("USD", "EGP")


async def test_a_refusal_is_an_error() -> None:
    with pytest.raises(ValueError):
        await _rates(ANSWER, 503).fetch("USD", "EGP")
