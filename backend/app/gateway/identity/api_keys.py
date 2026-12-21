"""API keys for machines (GW§7.5): `tpm_<env>_<prefix>_<secret>`.

Only the prefix and a SHA-256 of the whole key are stored. Keys are long random values, so a
fast hash is enough; lookup is by prefix and the comparison takes constant time."""

import hashlib
import hmac
import re
import secrets
import string
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from app.gateway.ports import ApiKeyFacts

__all__ = ["ApiKeyFacts", "NewKey", "generate_key", "hash_key", "matches", "prefix_of", "usable"]

KEY_BRAND = "tpm"
PREFIX_LENGTH = 8
_ALPHABET = string.ascii_lowercase + string.digits
_KEY = re.compile(
    r"^(?P<brand>[a-z]+)_(?P<env>live|test)_(?P<prefix>[a-z0-9]{8})_[A-Za-z0-9_-]{40,64}$"
)

KeyEnv = Literal["live", "test"]


@dataclass(frozen=True)
class NewKey:
    raw: str  # shown once, never stored
    prefix: str
    key_hash: str


def hash_key(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def generate_key(env: KeyEnv, brand: str = KEY_BRAND) -> NewKey:
    prefix = "".join(secrets.choice(_ALPHABET) for _ in range(PREFIX_LENGTH))
    raw = f"{brand}_{env}_{prefix}_{secrets.token_urlsafe(32)}"
    return NewKey(raw, prefix, hash_key(raw))


def prefix_of(raw: str, brand: str = KEY_BRAND) -> str | None:
    """The key's prefix if it is shaped like one of ours, else None (no lookup needed)."""
    match = _KEY.match(raw)
    if match is None or match["brand"] != brand:
        return None
    return match["prefix"]


def matches(raw: str, facts: ApiKeyFacts) -> bool:
    return hmac.compare_digest(hash_key(raw), facts.key_hash)


def usable(facts: ApiKeyFacts, now: datetime) -> bool:
    if facts.revoked_at is not None:
        return False
    return facts.expires_at is None or facts.expires_at > now
