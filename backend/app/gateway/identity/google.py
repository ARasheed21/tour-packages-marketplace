"""Google sign-in (GW§7.4): check the ID token Google Identity Services gave the page.

RS256 against Google's published keys, fetched through a ResilientClient and kept as long as
Google's Cache-Control allows; an unknown `kid` forces one early refresh (Google rotates keys).
Checks: issuer, audience (our client id), expiry with 60 s leeway, the nonce we handed out, and
a verified email. Keyed on `sub`: an email can change owners, a subject can't."""

import asyncio
import json
import re
import time
from dataclasses import dataclass
from typing import Any

import jwt
from jwt.algorithms import RSAAlgorithm

from app.gateway.errors import GatewayError
from app.gateway.outbound import ResilientClient

JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = ("accounts.google.com", "https://accounts.google.com")
LEEWAY_SECONDS = 60
DEFAULT_KEYS_SECONDS = 3600.0
MIN_REFRESH_SECONDS = 30.0  # unknown kids can't make us fetch more often than this
_MAX_AGE = re.compile(r"max-age=(\d+)")


class GoogleTokenInvalid(GatewayError):
    def __init__(self, reason: str = "invalid") -> None:
        super().__init__(
            "GOOGLE_TOKEN_INVALID", "Google sign-in did not work. Please try again.", 401
        )
        self.reason = reason  # for the log, never the answer


@dataclass(frozen=True)
class GoogleIdentity:
    subject: str
    email: str
    name: str | None


class GoogleKeys:
    """Google's signing keys by kid, refreshed when stale or when a kid is unknown."""

    def __init__(self, client: ResilientClient, url: str = JWKS_URL) -> None:
        self.client = client
        self.url = url
        self._keys: dict[str, Any] = {}
        self._fresh_until = 0.0
        self._fetched_at = 0.0
        self._lock = asyncio.Lock()

    async def get(self, kid: str) -> Any | None:
        now = time.monotonic()
        if now >= self._fresh_until or (
            kid not in self._keys and now - self._fetched_at >= MIN_REFRESH_SECONDS
        ):
            await self._refresh(kid)
        return self._keys.get(kid)

    async def _refresh(self, kid: str) -> None:
        async with self._lock:
            now = time.monotonic()
            # Another request refreshed while this one waited.
            if now < self._fresh_until and (
                kid in self._keys or now - self._fetched_at < MIN_REFRESH_SECONDS
            ):
                return
            response = await self.client.get(self.url)
            if response.status_code != 200:
                raise GoogleTokenInvalid("jwks_unavailable")
            keys: dict[str, Any] = {}
            for jwk in response.json().get("keys", []):
                if jwk.get("kty") == "RSA" and isinstance(jwk.get("kid"), str):
                    keys[jwk["kid"]] = RSAAlgorithm.from_jwk(json.dumps(jwk))
            match = _MAX_AGE.search(response.headers.get("cache-control", ""))
            seconds = float(match[1]) if match else DEFAULT_KEYS_SECONDS
            self._keys = keys
            self._fetched_at = now
            self._fresh_until = now + max(seconds, MIN_REFRESH_SECONDS)


class GoogleVerifier:
    def __init__(self, client_id: str, keys: GoogleKeys) -> None:
        self.client_id = client_id
        self.keys = keys

    async def verify(self, credential: str, nonce: str | None) -> GoogleIdentity:
        try:
            header = jwt.get_unverified_header(credential)
        except jwt.PyJWTError:
            raise GoogleTokenInvalid("malformed") from None
        kid = header.get("kid")
        if header.get("alg") != "RS256" or not isinstance(kid, str):
            raise GoogleTokenInvalid("alg")
        key = await self.keys.get(kid)
        if key is None:
            raise GoogleTokenInvalid("unknown_kid")
        try:
            claims: dict[str, Any] = jwt.decode(
                credential,
                key,
                algorithms=["RS256"],
                audience=self.client_id,
                issuer=ISSUERS,
                leeway=LEEWAY_SECONDS,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            )
        except jwt.PyJWTError as exc:
            raise GoogleTokenInvalid(type(exc).__name__) from None
        if not nonce or claims.get("nonce") != nonce:
            raise GoogleTokenInvalid("nonce")
        if claims.get("email_verified") is not True:
            raise GoogleTokenInvalid("email_unverified")
        email = claims.get("email")
        if not isinstance(email, str) or "@" not in email:
            raise GoogleTokenInvalid("email")
        name = claims.get("name")
        return GoogleIdentity(
            subject=str(claims["sub"]),
            email=email.lower(),
            name=name if isinstance(name, str) else None,
        )
