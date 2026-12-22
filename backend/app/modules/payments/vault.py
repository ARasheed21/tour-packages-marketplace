"""Bank details are encrypted before they reach the database, and the key is only in the
environment: a copy of the database alone shows the last four characters."""

import base64
import json
import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.errors import ConflictError


class Unreadable(Exception):
    """Written with a key that is gone, damaged, or somebody else's."""


@dataclass(frozen=True)
class BankAccount:
    account_holder: str
    bank_name: str
    iban: str


class Vault:
    """Encrypts with the first key and reads with all of them, so that a key can be replaced."""

    def __init__(self, keys: Sequence[str]) -> None:
        self._fernet = MultiFernet([Fernet(_derive(key)) for key in keys]) if keys else None

    @property
    def usable(self) -> bool:
        return self._fernet is not None

    def seal(self, payee_id: uuid.UUID, account: BankAccount) -> str:
        # The payee is part of it: a row copied to another payee can't be read.
        plain = json.dumps(asdict(account) | {"payee": str(payee_id)}).encode()
        return self._keys().encrypt(plain).decode()

    def open(self, payee_id: uuid.UUID, secret: str) -> BankAccount:
        keys = self._keys()
        try:
            found = json.loads(keys.decrypt(secret.encode()))
        except InvalidToken as exc:
            raise Unreadable from exc
        if found.pop("payee") != str(payee_id):
            raise Unreadable
        return BankAccount(**found)

    def _keys(self) -> MultiFernet:
        if self._fernet is None:
            raise unavailable()
        return self._fernet


def _derive(key: str) -> bytes:
    """Any long random text can be the key. It is random already, so it needs no slow hash."""
    derived = HKDF(SHA256(), 32, salt=None, info=b"payout-details").derive(key.encode())
    return base64.urlsafe_b64encode(derived)


def unavailable() -> ConflictError:
    return ConflictError(
        "PAYOUT_DETAILS_UNAVAILABLE", "Bank details can't be saved or read right now."
    )
