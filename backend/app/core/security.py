import asyncio
import hashlib
import secrets
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from functools import partial

from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.core.errors import AppError, UnauthenticatedError
from app.gateway import GatewayError
from app.gateway.identity import KeyRing, SigningKey, parse_keys
from app.modules.users.models import UserRole

_password_hash = PasswordHash((Argon2Hasher(),))


def hash_password(raw: str) -> str:
    return _password_hash.hash(raw)


def verify_password(raw: str, hashed: str) -> bool:
    try:
        return _password_hash.verify(raw, hashed)
    except Exception:
        return False


# Argon2 is slow and needs 64 MB on purpose. One at a time keeps the memory bounded, and a thread
# keeps the API answering other requests meanwhile.
_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="passwords")
MAX_WAITING = 8  # more would wait for many seconds, so tell them to come back instead
_waiting = 0


async def _in_worker[**P, T](func: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Do not hold a database connection while awaiting this: it can take seconds."""
    global _waiting
    if _waiting >= MAX_WAITING:
        raise AppError("SERVER_BUSY", "Too many people are signing in. Please try again.", 503)
    _waiting += 1
    try:
        call = partial(func, *args, **kwargs)
        return await asyncio.get_running_loop().run_in_executor(_worker, call)
    finally:
        _waiting -= 1


async def hash_password_async(raw: str) -> str:
    return await _in_worker(hash_password, raw)


async def verify_password_async(raw: str, hashed: str) -> bool:
    return await _in_worker(verify_password, raw, hashed)


# --- Access tokens -------------------------------------------------------------
# Signed and checked by the gateway's key ring (GW§7.2). Tokens from before the ring existed
# (no kid) are accepted for one token lifetime after this process starts.

_STARTED = datetime.now(UTC)


def key_ring(settings: Settings) -> KeyRing:
    ttl = timedelta(minutes=settings.access_token_ttl_minutes)
    legacy_secret = settings.jwt_secret.get_secret_value()
    keys = (
        parse_keys(settings.jwt_keys.get_secret_value())
        if settings.jwt_keys is not None
        else [SigningKey("k0", legacy_secret, "current")]
    )
    return KeyRing(
        keys,
        issuer=settings.jwt_issuer,
        audience=settings.jwt_audience,
        ttl=ttl,
        legacy_secret=legacy_secret,
        legacy_until=_STARTED + ttl,
    )


class AccessClaims(BaseModel):
    sub: uuid.UUID
    role: UserRole
    ver: int = 0  # tokens from before this claim existed
    sid: uuid.UUID | None = None


def create_access_token(
    user_id: uuid.UUID,
    role: UserRole,
    *,
    settings: Settings,
    version: int = 0,
    session_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> str:
    return key_ring(settings).sign(
        user_id,
        session_id=session_id,
        claims={"role": role.value, "ver": version},
        now=now,
    )


def decode_access_token(token: str, settings: Settings) -> AccessClaims:
    try:
        claims = key_ring(settings).verify(token)
    except GatewayError as exc:  # the same code and message, as the app's own error
        raise UnauthenticatedError(exc.code, exc.message) from exc
    try:
        return AccessClaims.model_validate(dict(claims.extra))
    except ValidationError as exc:
        raise UnauthenticatedError() from exc


# --- Opaque tokens (refresh, password reset) -----------------------------------


def new_opaque_token() -> tuple[str, str]:
    """Return (raw, sha256_hex). Only the hash is ever stored."""
    raw = secrets.token_urlsafe(32)
    return raw, hash_opaque_token(raw)


def hash_opaque_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()
