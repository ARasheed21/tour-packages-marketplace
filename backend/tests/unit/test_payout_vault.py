"""Bank details: how they are encrypted, and which IBANs are accepted."""

import uuid

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from app.core.errors import ConflictError
from app.modules.payments.schemas import PayoutDetailsIn
from app.modules.payments.split import divide, split
from app.modules.payments.vault import BankAccount, Unreadable, Vault

OLD, NEW = "o" * 32, "n" * 32
OWNER = uuid.UUID(int=1)
ACCOUNT = BankAccount("شركة النيل", "Banque Misr", "EG380019000500000000263180002")


def test_only_the_key_and_the_owner_open_it() -> None:
    secret = Vault([OLD]).seal(OWNER, ACCOUNT)
    assert ACCOUNT.iban not in secret and secret != Vault([OLD]).seal(OWNER, ACCOUNT)
    assert Vault([OLD]).open(OWNER, secret) == ACCOUNT
    assert Vault([NEW, OLD]).open(OWNER, secret) == ACCOUNT
    for vault, owner, text in (
        (Vault([NEW]), OWNER, secret),
        (Vault([OLD]), uuid.UUID(int=2), secret),
        (Vault([OLD]), OWNER, secret[:-6] + "AAAAAA"),
        (Vault([OLD]), OWNER, "nonsense"),
    ):
        with pytest.raises(Unreadable):
            vault.open(owner, text)


def test_a_new_key_is_used_from_then_on() -> None:
    secret = Vault([NEW, OLD]).seal(OWNER, ACCOUNT)
    assert Vault([NEW]).open(OWNER, secret) == ACCOUNT


def test_without_a_key_it_says_so() -> None:
    assert not Vault([]).usable
    with pytest.raises(ConflictError):
        Vault([]).seal(OWNER, ACCOUNT)


def _iban(value: str) -> str:
    return PayoutDetailsIn(account_holder="x", bank_name="y", iban=value).iban


@pytest.mark.parametrize(
    "iban",
    [ACCOUNT.iban, "GB82 WEST 1234 5698 7654 32", "de89370400440532013000"],
)
def test_real_ibans_pass(iban: str) -> None:
    assert _iban(iban) == iban.replace(" ", "").upper()


@given(place=st.integers(2, 28), digit=st.sampled_from("0123456789"))
def test_one_wrong_digit_is_always_found(place: int, digit: str) -> None:
    right = ACCOUNT.iban
    wrong = right[:place] + digit + right[place + 1 :]
    if wrong != right:
        with pytest.raises(ValidationError):
            _iban(wrong)


@given(
    paid=st.integers(1, 10**10),
    price=st.integers(1, 10**8),
    penalty=st.integers(0, 10**8),
    percent=st.integers(0, 100),
    later=st.integers(0, 10**10),
)
def test_the_parts_always_add_up(
    paid: int, price: int, penalty: int, percent: int, later: int
) -> None:
    parts = split(paid, price, penalty, percent)
    assert parts.refund + parts.commission + parts.payee == paid
    assert divide(parts.kept, percent) == (parts.commission, parts.payee)
    kept = max(0, parts.kept - later)
    commission, share = divide(kept, percent)
    assert commission + share == kept and 0 <= share <= parts.payee
