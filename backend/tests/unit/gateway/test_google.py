"""Google's ID token, checked against our own RSA key served as a fake JWKS (GW§15)."""

import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from jwt.algorithms import RSAAlgorithm

from app.gateway import ResilientClient
from app.gateway.identity import GoogleKeys, GoogleTokenInvalid, GoogleVerifier

CLIENT_ID = "123-abc.apps.googleusercontent.com"
NONCE = "n-0123456789"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def jwks(*pairs: tuple[str, Any]) -> dict[str, Any]:
    keys = []
    for kid, private in pairs:
        jwk = json.loads(RSAAlgorithm.to_jwk(private.public_key()))
        keys.append(jwk | {"kid": kid, "alg": "RS256", "use": "sig"})
    return {"keys": keys}


class Google:
    """Serves the JWKS and counts fetches."""

    def __init__(self, *pairs: tuple[str, Any]) -> None:
        self.document = jwks(*pairs)
        self.fetches = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.fetches += 1
        return httpx.Response(
            200, json=self.document, headers={"cache-control": "public, max-age=19000"}
        )

    def verifier(self) -> GoogleVerifier:
        client = ResilientClient("google.jwks", transport=httpx.MockTransport(self.handler))
        return GoogleVerifier(CLIENT_ID, GoogleKeys(client))


def token(key: Any = KEY, kid: str = "g1", alg: str = "RS256", **claims: Any) -> str:
    now = datetime.now(UTC)
    payload = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": "110169484474386276334",
        "email": "Mona@Example.com",
        "email_verified": True,
        "name": "Mona Hassan",
        "nonce": NONCE,
        "iat": now,
        "exp": now + timedelta(hours=1),
    } | claims
    return jwt.encode({k: v for k, v in payload.items() if v is not None}, key, alg, {"kid": kid})


async def test_a_good_token_names_the_person() -> None:
    found = await Google(("g1", KEY)).verifier().verify(token(), NONCE)
    assert (found.subject, found.email, found.name) == (
        "110169484474386276334",
        "mona@example.com",
        "Mona Hassan",
    )


async def test_both_issuer_spellings_are_google() -> None:
    assert await Google(("g1", KEY)).verifier().verify(token(iss="accounts.google.com"), NONCE)


@pytest.mark.parametrize(
    "claims",
    [
        {"aud": "someone-else.apps.googleusercontent.com"},
        {"iss": "https://evil.example.com"},
        {"exp": datetime.now(UTC) - timedelta(minutes=5)},
        {"email_verified": False},
        {"email_verified": None},
        {"nonce": "another"},
        {"nonce": None},
        {"sub": None},
    ],
)
async def test_each_claim_is_checked(claims: dict[str, Any]) -> None:
    with pytest.raises(GoogleTokenInvalid):
        await Google(("g1", KEY)).verifier().verify(token(**claims), NONCE)


async def test_no_nonce_cookie_means_no() -> None:
    with pytest.raises(GoogleTokenInvalid):
        await Google(("g1", KEY)).verifier().verify(token(), None)


async def test_a_token_signed_by_someone_else_is_refused() -> None:
    with pytest.raises(GoogleTokenInvalid):
        await Google(("g1", KEY)).verifier().verify(token(key=OTHER), NONCE)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


async def test_alg_none_and_hs256_with_the_public_key_are_refused() -> None:
    google = Google(("g1", KEY))
    public_pem = KEY.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
    payload = jwt.decode(token(), options={"verify_signature": False})
    body = _b64(json.dumps(payload).encode())
    # The classic confusion: HMAC "signed" with the public key, which anyone has.
    head = _b64(json.dumps({"alg": "HS256", "kid": "g1"}).encode())
    signature = _b64(hmac.new(public_pem, f"{head}.{body}".encode(), hashlib.sha256).digest())
    forged = f"{head}.{body}.{signature}"
    unsigned = f"{_b64(json.dumps({'alg': 'none', 'kid': 'g1'}).encode())}.{body}."
    for bad in (forged, unsigned):
        with pytest.raises(GoogleTokenInvalid):
            await google.verifier().verify(bad, NONCE)


async def test_an_unknown_kid_refreshes_the_keys_once() -> None:
    google = Google(("g1", KEY))
    verifier = google.verifier()
    await verifier.verify(token(), NONCE)
    assert google.fetches == 1
    await verifier.verify(token(), NONCE)
    assert google.fetches == 1  # cached per Cache-Control
    google.document = jwks(("g1", KEY), ("g2", OTHER))  # Google rotated
    verifier.keys._fetched_at -= 60  # past the minimum interval between forced refreshes
    assert await verifier.verify(token(key=OTHER, kid="g2"), NONCE)
    assert google.fetches == 2
    with pytest.raises(GoogleTokenInvalid):
        await verifier.verify(token(kid="g9"), NONCE)
    assert google.fetches == 2  # unknown kids can't make us fetch again right away
