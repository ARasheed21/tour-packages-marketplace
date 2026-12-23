import base64
import json
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pydantic import SecretStr
from uuid6 import uuid7

from app.core.config import get_settings
from app.core.errors import UnauthenticatedError
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_opaque_token,
    new_opaque_token,
)
from app.modules.users.models import UserRole

settings = get_settings()


def test_round_trip() -> None:
    uid = uuid7()
    token = create_access_token(uid, UserRole.provider, settings=settings)
    claims = decode_access_token(token, settings)
    assert claims.sub == uid
    assert claims.role is UserRole.provider


def test_expired_token_is_token_expired() -> None:
    token = create_access_token(
        uuid7(), UserRole.traveler, settings=settings, now=datetime.now(UTC) - timedelta(minutes=16)
    )
    with pytest.raises(UnauthenticatedError) as exc:
        decode_access_token(token, settings)
    assert exc.value.code == "TOKEN_EXPIRED"


def _encode(payload: dict[str, object], secret: str | None = None) -> str:
    return jwt.encode(
        payload,
        secret or settings.jwt_secret.get_secret_value(),
        algorithm="HS256",
        headers={"kid": "k0"},
    )


def _payload(**overrides: object) -> dict[str, object]:
    now = datetime.now(UTC)
    base: dict[str, object] = {
        "sub": str(uuid7()),
        "role": "traveler",
        "type": "access",
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": now,
        "exp": now + timedelta(minutes=5),
        "jti": uuid7().hex,
    }
    base.update(overrides)
    return base


def test_the_payload_of_these_tests_is_a_good_one() -> None:
    assert decode_access_token(_encode(_payload()), settings).role is UserRole.traveler


def test_a_token_without_a_key_id_is_rejected() -> None:
    secret = settings.jwt_secret.get_secret_value()
    with pytest.raises(UnauthenticatedError):
        decode_access_token(jwt.encode(_payload(), secret, algorithm="HS256"), settings)


def test_jwt_keys_replace_the_secret_at_once() -> None:
    """Also right after a start: a leaked JWT_SECRET must open nothing."""
    keys = json.dumps([{"kid": "k1", "secret": "n" * 40, "status": "current"}])
    replaced = settings.model_copy(update={"jwt_keys": SecretStr(keys)})
    fresh = create_access_token(uuid7(), UserRole.admin, settings=replaced)
    assert decode_access_token(fresh, replaced).role is UserRole.admin
    secret = settings.jwt_secret.get_secret_value()
    for token in (
        _encode(_payload(role="admin")),
        jwt.encode(_payload(role="admin"), secret, algorithm="HS256"),
    ):
        with pytest.raises(UnauthenticatedError):
            decode_access_token(token, replaced)


def test_refresh_type_is_rejected() -> None:
    with pytest.raises(UnauthenticatedError) as exc:
        decode_access_token(_encode(_payload(type="refresh")), settings)
    assert exc.value.code == "UNAUTHENTICATED"


def test_wrong_secret_is_rejected() -> None:
    token = _encode(_payload(), secret="another-secret-that-is-at-least-32-bytes!!")
    with pytest.raises(UnauthenticatedError):
        decode_access_token(token, settings)


def test_alg_none_is_rejected() -> None:
    header = base64.urlsafe_b64encode(json.dumps({"alg": "none", "typ": "JWT"}).encode())
    body = base64.urlsafe_b64encode(
        json.dumps(
            {"sub": str(uuid7()), "role": "admin", "type": "access", "iat": 1, "exp": 4e9}
        ).encode()
    )
    token = f"{header.decode().rstrip('=')}.{body.decode().rstrip('=')}."
    with pytest.raises(UnauthenticatedError):
        decode_access_token(token, settings)


def test_garbage_is_rejected() -> None:
    with pytest.raises(UnauthenticatedError):
        decode_access_token("not.a.jwt", settings)


def test_opaque_token_pair() -> None:
    raw, digest = new_opaque_token()
    assert len(raw) == 43
    assert len(digest) == 64
    assert hash_opaque_token(raw) == digest
