"""Google sign-in and linking (GW§7.4), with Google's token check replaced by a stand-in.
The real check is tested with our own keys in tests/unit/gateway/test_google.py."""

from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.gateway.identity import GoogleIdentity, GoogleTokenInvalid
from app.modules.audit.models import AuditEvent
from app.modules.auth.models import AuthSession, UserIdentity
from app.modules.users.models import User, UserRole, UserStatus
from tests.factories import DEFAULT_PASSWORD, make_user
from tests.helpers import auth_headers

GOOGLE = "/api/v1/auth/google"
IDENTITIES = "/api/v1/auth/identities"
CREDENTIAL = "header.payload.signature-from-google"


class FakeGoogle:
    """Accepts any credential whose nonce matches, as the person `identity`."""

    def __init__(self) -> None:
        self.identity = GoogleIdentity("google-sub-1", "mona@example.com", "Mona Hassan")
        self.nonces: list[str | None] = []

    async def verify(self, credential: str, nonce: str | None) -> GoogleIdentity:
        self.nonces.append(nonce)
        if not nonce or credential != CREDENTIAL:
            raise GoogleTokenInvalid("test")
        return self.identity


@pytest.fixture
def google(app: FastAPI) -> FakeGoogle:
    fake = FakeGoogle()
    app.state.google = fake
    return fake


async def sign_in(client: AsyncClient, credential: str = CREDENTIAL) -> Any:
    client.cookies.clear()
    nonce = await client.get(f"{GOOGLE}/nonce")
    assert nonce.status_code == 200
    cookie = nonce.headers["set-cookie"]
    assert "httponly" in cookie.lower() and "path=/api/v1/auth" in cookie.lower()
    value = cookie.split(";", 1)[0].split("=", 1)[1]
    assert value == nonce.json()["nonce"]
    return await client.post(
        GOOGLE, json={"credential": credential}, headers={"Cookie": f"google_nonce={value}"}
    )


async def test_google_is_off_without_a_client_id(client: AsyncClient) -> None:
    assert (await client.get(f"{GOOGLE}/nonce")).status_code == 404
    r = await client.post(GOOGLE, json={"credential": CREDENTIAL})
    assert (r.status_code, r.json()["error"]["code"]) == (404, "NOT_FOUND")


async def test_a_new_google_account_becomes_a_traveler_without_a_password(
    client: AsyncClient, db_session: AsyncSession, google: FakeGoogle
) -> None:
    r = await sign_in(client)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["user"]["email"] == "mona@example.com"
    assert body["user"]["role"] == "traveler"
    assert "refresh_token=" in r.headers["set-cookie"]
    user = (await db_session.scalars(select(User).where(User.email == "mona@example.com"))).one()
    assert user.password_hash is None and user.email_verified_at is not None
    assert user.name == "Mona Hassan"
    session = (await db_session.scalars(select(AuthSession))).one()
    assert session.auth_method == "google"
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    identities = (await client.get(IDENTITIES, headers=headers)).json()
    assert identities["has_password"] is False
    assert identities["google"]["email"] == "mona@example.com"
    assert identities["google_available"] is True

    again = await sign_in(client)  # the same Google account later: the same person
    assert again.json()["user"]["id"] == body["user"]["id"]
    count = await db_session.scalar(select(func.count()).select_from(User))
    assert count == 1
    actions = (await db_session.scalars(select(AuditEvent.action))).all()
    assert actions.count("user.logged_in") == 2 and "user.registered" in actions


async def test_a_wrong_token_or_missing_nonce_is_refused(
    client: AsyncClient, google: FakeGoogle
) -> None:
    r = await sign_in(client, credential="x" * 40)
    assert (r.status_code, r.json()["error"]["code"]) == (401, "GOOGLE_TOKEN_INVALID")
    client.cookies.clear()
    r = await client.post(GOOGLE, json={"credential": CREDENTIAL})
    assert r.json()["error"]["code"] == "GOOGLE_TOKEN_INVALID"
    assert google.nonces[-1] is None


async def test_an_email_with_a_password_account_must_link_first(
    client: AsyncClient, db_session: AsyncSession, google: FakeGoogle
) -> None:
    await make_user(db_session, email="Mona@Example.com")
    r = await sign_in(client)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "ACCOUNT_EXISTS_LINK_REQUIRED")
    assert await db_session.scalar(select(func.count()).select_from(UserIdentity)) == 0


async def test_suspended_accounts_cannot_sign_in_with_google(
    client: AsyncClient, db_session: AsyncSession, google: FakeGoogle
) -> None:
    await sign_in(client)
    await db_session.execute(update(User).values(status=UserStatus.suspended))
    r = await sign_in(client)
    assert (r.status_code, r.json()["error"]["code"]) == (403, "ACCOUNT_SUSPENDED")


async def _password_session(client: AsyncClient, user: User) -> dict[str, str]:
    client.cookies.clear()
    r = await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": DEFAULT_PASSWORD}
    )
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def _link(client: AsyncClient, headers: dict[str, str]) -> Any:
    client.cookies.clear()
    nonce = (await client.get(f"{GOOGLE}/nonce")).json()["nonce"]
    return await client.post(
        f"{IDENTITIES}/google",
        json={"credential": CREDENTIAL},
        headers=headers | {"Cookie": f"google_nonce={nonce}"},
    )


async def test_linking_then_signing_in_with_google(
    client: AsyncClient, db_session: AsyncSession, google: FakeGoogle
) -> None:
    user = await make_user(db_session, email="mona@example.com")
    r = await _link(client, await _password_session(client, user))
    assert r.status_code == 200, r.text
    assert r.json()["google"]["email"] == "mona@example.com" and r.json()["has_password"]
    r = await sign_in(client)
    assert r.json()["user"]["id"] == str(user.id)
    actions = (await db_session.scalars(select(AuditEvent.action))).all()
    assert "user.identity_linked" in actions


async def test_linking_needs_a_password_session(
    client: AsyncClient, db_session: AsyncSession, google: FakeGoogle
) -> None:
    user = await make_user(db_session)
    r = await _link(client, auth_headers(user))  # a token without a session: not a password one
    assert (r.status_code, r.json()["error"]["code"]) == (403, "PASSWORD_SIGN_IN_REQUIRED")
    google_user = (await sign_in(client)).json()
    headers = {"Authorization": f"Bearer {google_user['access_token']}"}
    r = await _link(client, headers)
    assert r.json()["error"]["code"] == "PASSWORD_SIGN_IN_REQUIRED"


async def test_a_google_account_links_to_one_account_only(
    client: AsyncClient, db_session: AsyncSession, google: FakeGoogle
) -> None:
    first = await make_user(db_session)
    second = await make_user(db_session)
    assert (await _link(client, await _password_session(client, first))).status_code == 200
    r = await _link(client, await _password_session(client, second))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "IDENTITY_ALREADY_LINKED")
    google.identity = GoogleIdentity("google-sub-2", "other@example.com", None)
    r = await _link(client, await _password_session(client, first))
    assert r.json()["error"]["code"] == "IDENTITY_ALREADY_LINKED"  # one Google per account


async def test_the_last_way_in_cannot_be_removed(
    client: AsyncClient, db_session: AsyncSession, google: FakeGoogle
) -> None:
    body = (await sign_in(client)).json()
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    r = await client.delete(f"{IDENTITIES}/google", headers=headers)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "LAST_SIGN_IN_METHOD")

    linked = await make_user(db_session, email="pat@example.com")
    google.identity = GoogleIdentity("google-sub-3", "pat@example.com", None)
    password = await _password_session(client, linked)
    await _link(client, password)
    r = await client.delete(f"{IDENTITIES}/google", headers=password)
    assert r.status_code == 200 and r.json()["google"] is None
    r = await client.delete(f"{IDENTITIES}/google", headers=password)
    assert r.status_code == 404


async def test_google_only_accounts_get_no_hint_from_the_password_form(
    client: AsyncClient, google: FakeGoogle
) -> None:
    await sign_in(client)
    client.cookies.clear()
    r = await client.post(
        "/api/v1/auth/login", json={"email": "mona@example.com", "password": "anything-at-all"}
    )
    assert (r.status_code, r.json()["error"]["code"]) == (401, "INVALID_CREDENTIALS")


async def test_admins_made_with_the_script_can_link_too(
    client: AsyncClient, db_session: AsyncSession, google: FakeGoogle
) -> None:
    admin = await make_user(db_session, role=UserRole.admin, email="mona@example.com")
    assert (await _link(client, await _password_session(client, admin))).status_code == 200
    assert (await sign_in(client)).json()["user"]["role"] == "admin"
