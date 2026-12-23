"""Google sign-in and linking (GW§7.4), with Google's token check replaced by a stand-in.
The real check is tested with our own keys in tests/unit/gateway/test_google.py."""

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.gateway.identity import GoogleIdentity, GoogleTokenInvalid
from app.modules.audit.models import AuditEvent
from app.modules.auth.models import AuthSession, UserIdentity
from app.modules.auth.repository import AuthRepository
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


async def _link(
    client: AsyncClient, headers: dict[str, str], password: str = DEFAULT_PASSWORD
) -> Any:
    client.cookies.clear()
    nonce = (await client.get(f"{GOOGLE}/nonce")).json()["nonce"]
    return await client.post(
        f"{IDENTITIES}/google",
        json={"credential": CREDENTIAL, "password": password},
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


async def test_admins_cannot_connect_or_use_google(
    client: AsyncClient, db_session: AsyncSession, google: FakeGoogle
) -> None:
    admin = await make_user(db_session, role=UserRole.admin, email="mona@example.com")
    r = await _link(client, await _password_session(client, admin))
    assert (r.status_code, r.json()["error"]["code"]) == (403, "ADMIN_PASSWORD_ONLY")
    # One connected before this rule existed does not work either.
    db_session.add(
        UserIdentity(
            user_id=admin.id,
            provider="google",
            subject=google.identity.subject,
            email_at_link=google.identity.email,
        )
    )
    await db_session.flush()
    r = await sign_in(client)
    assert (r.status_code, r.json()["error"]["code"]) == (403, "ADMIN_PASSWORD_ONLY")


async def test_connecting_needs_the_password_and_tells_the_owner(
    client: AsyncClient,
    db_session: AsyncSession,
    google: FakeGoogle,
    outbox: list[tuple[str, str, str]],
) -> None:
    user = await make_user(db_session, email="sara@example.com")
    headers = await _password_session(client, user)
    r = await _link(client, headers, password="not-the-password")
    assert (r.status_code, r.json()["error"]["code"]) == (403, "WRONG_PASSWORD")
    assert outbox == [] and google.nonces == []  # refused before asking Google
    assert (await _link(client, headers)).status_code == 200
    assert [m[0] for m in outbox] == ["sara@example.com"]
    assert "mona@example.com" in outbox[0][2]
    assert (await _link(client, headers)).status_code == 200  # again: nothing new to tell
    assert len(outbox) == 1


async def test_connecting_stops_when_the_account_changed_while_google_answered(
    client: AsyncClient,
    db_session: AsyncSession,
    google: FakeGoogle,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = await make_user(db_session, email="sara@example.com")
    headers = await _password_session(client, user)

    async def signed_out_meanwhile(credential: str, nonce: str | None) -> GoogleIdentity:
        await AuthRepository(db_session).revoke_all_for_user(user.id, datetime.now(UTC))
        return google.identity

    monkeypatch.setattr(google, "verify", signed_out_meanwhile)
    r = await _link(client, headers)
    assert (r.status_code, r.json()["error"]["code"]) == (401, "SESSION_ENDED")
    assert await db_session.scalar(select(func.count()).select_from(UserIdentity)) == 0


async def _reset(client: AsyncClient, email: str, outbox: list[tuple[str, str, str]]) -> None:
    client.cookies.clear()
    await client.post("/api/v1/auth/forgot-password", json={"email": email})
    code = outbox[-1][2].rsplit(" ", 1)[-1]
    r = await client.post(
        "/api/v1/auth/reset-password", json={"token": code, "new_password": "N3w-Passw0rd!"}
    )
    assert r.status_code == 204


async def test_a_password_reset_disconnects_somebody_elses_google(
    client: AsyncClient,
    db_session: AsyncSession,
    google: FakeGoogle,
    outbox: list[tuple[str, str, str]],
) -> None:
    user = await make_user(db_session, email="sara@example.com")
    google.identity = GoogleIdentity("stranger", "stranger@example.net", None)
    assert (await _link(client, await _password_session(client, user))).status_code == 200
    await _reset(client, "sara@example.com", outbox)
    assert outbox[-1][0] == "sara@example.com" and "stranger@example.net" in outbox[-1][2]

    body = (await sign_in(client)).json()  # a new account of their own, not Sara's
    assert body["user"]["id"] != str(user.id)
    unlinked = await db_session.scalar(
        select(AuditEvent).where(AuditEvent.action == "user.identity_unlinked")
    )
    assert unlinked is not None and unlinked.entity_id == user.id


async def test_a_password_reset_keeps_the_owners_google(
    client: AsyncClient,
    db_session: AsyncSession,
    google: FakeGoogle,
    outbox: list[tuple[str, str, str]],
) -> None:
    user = await make_user(db_session, email="Mona@example.com")
    assert (await _link(client, await _password_session(client, user))).status_code == 200
    await _reset(client, "mona@example.com", outbox)
    assert len(outbox) == 2  # connected, and the code: nothing was disconnected
    assert (await sign_in(client)).json()["user"]["id"] == str(user.id)


async def test_disconnecting_signs_out_the_devices_that_used_google(
    client: AsyncClient, db_session: AsyncSession, google: FakeGoogle
) -> None:
    user = await make_user(db_session, email="mona@example.com")
    password = await _password_session(client, user)
    await _link(client, password)
    first = {"Authorization": f"Bearer {(await sign_in(client)).json()['access_token']}"}
    second = {"Authorization": f"Bearer {(await sign_in(client)).json()['access_token']}"}
    assert (await client.delete(f"{IDENTITIES}/google", headers=second)).status_code == 200
    assert (await client.get("/api/v1/me", headers=first)).status_code == 401
    assert (await client.get("/api/v1/me", headers=second)).status_code == 200  # the one asking
    assert (await client.get("/api/v1/me", headers=password)).status_code == 200
