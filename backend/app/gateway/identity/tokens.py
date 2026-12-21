"""Our own access tokens (GW§7.2): HS256 with a ring of keys, each named by `kid`.

Sign with the current key; verify with any key the ring still accepts. Rotating a key signs
nobody out: add the new key as accepting, deploy, make it current, wait one token lifetime,
drop the old one. The algorithm is fixed here, never taken from the token."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

import jwt

from app.gateway.errors import GatewayError

ALGORITHM = "HS256"
LEEWAY_SECONDS = 30
MIN_SECRET_BYTES = 32

KeyStatus = Literal["current", "accepting"]


class TokenInvalid(GatewayError):
    def __init__(self) -> None:
        super().__init__("UNAUTHENTICATED", "Authentication is required.", 401)


class TokenExpired(GatewayError):
    def __init__(self) -> None:
        super().__init__("TOKEN_EXPIRED", "The access token has expired.", 401)


@dataclass(frozen=True)
class SigningKey:
    kid: str
    secret: str
    status: KeyStatus = "accepting"


def parse_keys(raw: str) -> list[SigningKey]:
    """`JWT_KEYS`: a JSON list of {"kid", "secret", "status"}. Exactly one is current."""
    try:
        items = json.loads(raw)
    except ValueError:
        raise ValueError("JWT_KEYS is not JSON") from None
    if not isinstance(items, list) or not items:
        raise ValueError("JWT_KEYS must be a non-empty list")
    keys: list[SigningKey] = []
    for item in items:
        if not isinstance(item, dict) or not {"kid", "secret"} <= item.keys():
            raise ValueError("each of JWT_KEYS needs a kid and a secret")
        status = item.get("status", "accepting")
        if status not in ("current", "accepting"):
            raise ValueError("a key's status is current or accepting")
        keys.append(SigningKey(str(item["kid"]), str(item["secret"]), status))
    return keys


@dataclass(frozen=True)
class Claims:
    sub: UUID
    session_id: UUID | None
    extra: Mapping[str, Any]
    legacy: bool  # signed before key ids existed


class KeyRing:
    def __init__(
        self,
        keys: Sequence[SigningKey],
        *,
        issuer: str,
        audience: str,
        ttl: timedelta,
        legacy_secret: str | None = None,
        legacy_until: datetime | None = None,
    ) -> None:
        current = [k for k in keys if k.status == "current"]
        if len(current) != 1:
            raise ValueError("a key ring needs exactly one current key")
        kids = [k.kid for k in keys]
        if len(set(kids)) != len(kids):
            raise ValueError("key ids must be unique")
        for key in keys:
            if len(key.secret.encode()) < MIN_SECRET_BYTES:
                raise ValueError(f"key {key.kid} is shorter than {MIN_SECRET_BYTES} bytes")
        self.current = current[0]
        self.keys = {k.kid: k for k in keys}
        self.issuer = issuer
        self.audience = audience
        self.ttl = ttl
        # Tokens from before this ring (no kid, iss, aud) are accepted until this time.
        self.legacy_secret = legacy_secret
        self.legacy_until = legacy_until

    @classmethod
    def single(cls, secret: str, **kwargs: Any) -> "KeyRing":
        """The ring of one key, named k0: what an app with only JWT_SECRET has."""
        return cls([SigningKey("k0", secret, "current")], **kwargs)

    def sign(
        self,
        subject: UUID,
        *,
        session_id: UUID | None = None,
        claims: Mapping[str, Any] | None = None,
        now: datetime | None = None,
    ) -> str:
        issued = now or datetime.now(UTC)
        payload: dict[str, Any] = {
            **(claims or {}),
            "sub": str(subject),
            "type": "access",
            "iss": self.issuer,
            "aud": self.audience,
            "iat": issued,
            "exp": issued + self.ttl,
            "jti": uuid4().hex,
        }
        if session_id is not None:
            payload["sid"] = str(session_id)
        return jwt.encode(
            payload, self.current.secret, algorithm=ALGORITHM, headers={"kid": self.current.kid}
        )

    def verify(self, token: str, *, now: datetime | None = None) -> Claims:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise TokenInvalid() from None
        if header.get("alg") != ALGORITHM:
            raise TokenInvalid()
        kid = header.get("kid")
        if kid is None:
            return self._verify_legacy(token, now)
        key = self.keys.get(kid) if isinstance(kid, str) else None
        if key is None:
            raise TokenInvalid()
        payload = self._decode(
            token,
            key.secret,
            issuer=self.issuer,
            audience=self.audience,
            require=["exp", "iat", "sub", "type", "iss", "aud"],
        )
        return self._claims(payload, legacy=False)

    def _verify_legacy(self, token: str, now: datetime | None) -> Claims:
        moment = now or datetime.now(UTC)
        if self.legacy_secret is None or self.legacy_until is None:
            raise TokenInvalid()
        if moment >= self.legacy_until:
            # Such a token is older than one lifetime by now: the website refreshes it.
            raise TokenExpired()
        payload = self._decode(token, self.legacy_secret, require=["exp", "iat", "sub", "type"])
        return self._claims(payload, legacy=True)

    @staticmethod
    def _decode(token: str, secret: str, require: list[str], **checks: Any) -> dict[str, Any]:
        try:
            payload: dict[str, Any] = jwt.decode(
                token,
                secret,
                algorithms=[ALGORITHM],
                leeway=LEEWAY_SECONDS,
                options={"require": require, "verify_aud": "audience" in checks},
                **checks,
            )
        except jwt.ExpiredSignatureError:
            raise TokenExpired() from None
        except jwt.PyJWTError:
            raise TokenInvalid() from None
        return payload

    @staticmethod
    def _claims(payload: dict[str, Any], *, legacy: bool) -> Claims:
        if payload.get("type") != "access":
            raise TokenInvalid()
        try:
            subject = UUID(str(payload["sub"]))
            sid = payload.get("sid")
            session_id = UUID(str(sid)) if sid is not None else None
        except ValueError:
            raise TokenInvalid() from None
        return Claims(subject, session_id, payload, legacy)
