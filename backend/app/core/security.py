import asyncio
import hashlib
import secrets
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from pydantic import BaseModel, ValidationError
from uuid6 import uuid7

from app.core.config import Settings
from app.core.errors import UnauthenticatedError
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


async def hash_password_async(raw: str) -> str:
    return await asyncio.get_running_loop().run_in_executor(_worker, hash_password, raw)


async def verify_password_async(raw: str, hashed: str) -> bool:
    return await asyncio.get_running_loop().run_in_executor(_worker, verify_password, raw, hashed)


# --- Access tokens -------------------------------------------------------------

_ALGORITHM = "HS256"


class AccessClaims(BaseModel):
    sub: uuid.UUID
    role: UserRole


def create_access_token(
    user_id: uuid.UUID,
    role: UserRole,
    *,
    settings: Settings,
    now: datetime | None = None,
) -> str:
    issued = now or datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "role": role.value,
        "type": "access",
        "iat": issued,
        "exp": issued + timedelta(minutes=settings.access_token_ttl_minutes),
        "jti": uuid7().hex,
    }
    return jwt.encode(payload, settings.jwt_secret.get_secret_value(), algorithm=_ALGORITHM)


def decode_access_token(token: str, settings: Settings) -> AccessClaims:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[_ALGORITHM],
            options={"require": ["exp", "iat", "sub", "type"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise UnauthenticatedError("TOKEN_EXPIRED", "The access token has expired.") from exc
    except jwt.PyJWTError as exc:
        raise UnauthenticatedError() from exc
    if payload.get("type") != "access":
        raise UnauthenticatedError()
    try:
        return AccessClaims.model_validate(payload)
    except ValidationError as exc:
        raise UnauthenticatedError() from exc


# --- Opaque tokens (refresh, password reset) -----------------------------------


def new_opaque_token() -> tuple[str, str]:
    """Return (raw, sha256_hex). Only the hash is ever stored."""
    raw = secrets.token_urlsafe(32)
    return raw, hash_opaque_token(raw)


def hash_opaque_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()
