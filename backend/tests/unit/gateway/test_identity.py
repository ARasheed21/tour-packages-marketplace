"""The identity part of the gateway on a bare app: key ring, authenticate, require, API keys."""

import base64
import json
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi import Depends
from starlette.requests import Request

from app.gateway import GatewayConfig, GatewayPorts, default_limits
from app.gateway.config import DefaultLimits
from app.gateway.identity import (
    ApiKeyFacts,
    Authenticator,
    KeyRing,
    Principal,
    SigningKey,
    TokenExpired,
    TokenInvalid,
    generate_key,
    ip_prefix,
    parse_keys,
    prefix_of,
    require,
    user_agent_summary,
)
from app.gateway.ports import UserFacts
from tests.unit.gateway.helpers import bare_app, client

A = "a" * 40
B = "b" * 40
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


def ring(*keys: SigningKey, **kw: object) -> KeyRing:
    options: dict[str, object] = {"issuer": "tpm-api", "audience": "tpm-web"}
    options["ttl"] = timedelta(minutes=15)
    options.update(kw)
    return KeyRing(list(keys) or [SigningKey("k1", A, "current")], **options)  # type: ignore[arg-type]


# --- key ring -------------------------------------------------------------------------------


def test_a_token_names_its_key_and_carries_the_session() -> None:
    sub, sid = uuid4(), uuid4()
    token = ring().sign(sub, session_id=sid, claims={"role": "admin"})
    assert jwt.get_unverified_header(token)["kid"] == "k1"
    claims = ring().verify(token)
    assert (claims.sub, claims.session_id, claims.legacy) == (sub, sid, False)
    assert claims.extra["role"] == "admin"


def test_rotation_signs_nobody_out() -> None:
    old = ring(SigningKey("k1", A, "current"))
    token = old.sign(uuid4())
    rotated = ring(SigningKey("k2", B, "current"), SigningKey("k1", A, "accepting"))
    assert rotated.verify(token).sub  # the old key still verifies
    new_token = rotated.sign(uuid4())
    assert jwt.get_unverified_header(new_token)["kid"] == "k2"
    dropped = ring(SigningKey("k2", B, "current"))
    with pytest.raises(TokenInvalid):
        dropped.verify(token)


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"aud": "someone-else"}, TokenInvalid),
        ({"iss": "someone-else"}, TokenInvalid),
        ({"type": "refresh"}, TokenInvalid),
        ({"exp": NOW - timedelta(minutes=1)}, TokenExpired),
    ],
)
def test_wrong_claims_are_refused(change: dict[str, object], error: type[Exception]) -> None:
    payload: dict[str, object] = {
        "sub": str(uuid4()),
        "type": "access",
        "iss": "tpm-api",
        "aud": "tpm-web",
        "iat": NOW - timedelta(minutes=2),
        "exp": NOW + timedelta(minutes=10),
    }
    payload.update(change)
    if "exp" in change:  # well past the leeway
        payload["exp"] = datetime.now(UTC) - timedelta(minutes=5)
    else:
        payload["iat"], payload["exp"] = datetime.now(UTC), datetime.now(UTC) + timedelta(minutes=5)
    token = jwt.encode(payload, A, algorithm="HS256", headers={"kid": "k1"})
    with pytest.raises(error):
        ring().verify(token)


def test_an_unknown_kid_or_another_algorithm_is_refused() -> None:
    good = ring().sign(uuid4())
    _, body, _ = good.split(".")
    payload = json.loads(base64.urlsafe_b64decode(body + "=="))
    for fields in ({"alg": "none", "kid": "k1"}, {"alg": "HS512", "kid": "k1"}):
        head = base64.urlsafe_b64encode(json.dumps(fields).encode()).decode().rstrip("=")
        with pytest.raises(TokenInvalid):
            ring().verify(f"{head}.{body}.")
    other = jwt.encode(payload, A, algorithm="HS256", headers={"kid": "nope"})
    with pytest.raises(TokenInvalid):
        ring().verify(other)


def test_old_tokens_without_kid_work_for_one_lifetime_only() -> None:
    legacy = jwt.encode(
        {
            "sub": str(uuid4()),
            "type": "access",
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(minutes=15),
        },
        A,
        algorithm="HS256",
    )
    open_ring = ring(legacy_secret=A, legacy_until=datetime.now(UTC) + timedelta(minutes=15))
    assert open_ring.verify(legacy).legacy
    closed = ring(legacy_secret=A, legacy_until=datetime.now(UTC) - timedelta(seconds=1))
    with pytest.raises(TokenExpired):  # the website refreshes it
        closed.verify(legacy)
    with pytest.raises(TokenInvalid):
        ring().verify(legacy)  # a ring that never had legacy tokens


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        "[]",
        '[{"kid": "k1"}]',
        f'[{{"kid": "k1", "secret": "{A}", "status": "old"}}]',
    ],
)
def test_bad_jwt_keys_are_refused(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_keys(raw)


def test_a_ring_needs_one_current_key_of_32_bytes() -> None:
    with pytest.raises(ValueError, match="exactly one current"):
        ring(SigningKey("k1", A), SigningKey("k2", B))
    with pytest.raises(ValueError, match="shorter"):
        ring(SigningKey("k1", "short", "current"))
    keys = parse_keys(f'[{{"kid": "k1", "secret": "{A}", "status": "current"}}]')
    assert keys == [SigningKey("k1", A, "current")]


# --- API keys -------------------------------------------------------------------------------


def test_keys_have_a_findable_prefix_and_only_a_hash_is_kept() -> None:
    new = generate_key("live")
    assert new.raw.startswith(f"tpm_live_{new.prefix}_")
    assert prefix_of(new.raw) == new.prefix
    assert new.key_hash != new.raw and len(new.key_hash) == 64
    assert prefix_of("tpm_live_short_x") is None
    assert prefix_of(new.raw.replace("tpm_", "abc_")) is None


def test_sessions_are_recognisable_not_locatable() -> None:
    chrome = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537"
    edge = chrome + " Edg/131.0"
    iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) Version/18 Safari/604.1"
    assert user_agent_summary(chrome) == "Chrome on Windows"
    assert user_agent_summary(edge) == "Edge on Windows"
    assert user_agent_summary(iphone) == "Safari on iOS"
    assert user_agent_summary(None) is None
    assert ip_prefix("197.34.12.200") == "197.34.12.0/24"
    assert ip_prefix("2001:db8:1:2:3::9") == "2001:db8:1::/48"
    assert ip_prefix("::ffff:10.1.2.3") == "10.1.2.0/24"
    assert ip_prefix("testclient") is None


# --- authenticate and require on a bare app -----------------------------------------------


class Users:
    def __init__(self, facts: UserFacts | None) -> None:
        self.facts = facts

    async def load_user(self, subject: UUID, session_id: UUID | None) -> UserFacts | None:
        return self.facts


class Keys:
    def __init__(self) -> None:
        self.items: dict[str, ApiKeyFacts] = {}
        self.touched: list[UUID] = []

    def add(self, scopes: set[str], **kw: object) -> str:
        new = generate_key("test")
        self.items[new.prefix] = ApiKeyFacts(
            id=uuid4(),
            prefix=new.prefix,
            key_hash=new.key_hash,
            scopes=frozenset(scopes),
            **kw,  # type: ignore[arg-type]
        )
        return new.raw

    async def find(self, prefix: str) -> ApiKeyFacts | None:
        return self.items.get(prefix)

    async def touch(self, key_id: UUID, at: datetime) -> None:
        self.touched.append(key_id)


USER = uuid4()


def facts(**kw: object) -> UserFacts:
    values: dict[str, object] = {
        "id": USER,
        "role": "admin",
        "status": "active",
        "token_version": 0,
    }
    values.update(kw)
    return UserFacts(**values)  # type: ignore[arg-type]


def identity_app(users: Users, keys: Keys, origin_lock: str = "off", **config: Any):  # type: ignore[no-untyped-def]
    auth = Authenticator(ring(), users=users, keys=keys)
    app = bare_app(
        GatewayConfig(origin_lock=origin_lock, **config), GatewayPorts(authenticator=auth)
    )  # type: ignore[arg-type]

    @app.get("/api/v1/whoami")
    async def whoami(p: Annotated[Principal, require()]) -> dict[str, str]:
        return {"kind": p.kind, "id": str(p.id)}

    @app.get("/api/v1/admins")
    async def admins(p: Annotated[Principal, require(roles={"admin"})]) -> dict[str, str]:
        return {"ok": "yes"}

    @app.post("/api/v1/jobs")
    async def jobs(p: Annotated[Principal, require(scopes={"jobs:run"})]) -> dict[str, str]:
        return {"ok": "yes"}

    return app, auth


def bearer(sid: UUID | None = None, ver: int = 0) -> dict[str, str]:
    return {"Authorization": f"Bearer {ring().sign(USER, session_id=sid, claims={'ver': ver})}"}


async def test_people_are_checked_against_live_facts() -> None:
    users, keys = Users(facts()), Keys()
    app, _ = identity_app(users, keys)
    async with client(app) as c:
        r = await c.get("/api/v1/whoami", headers=bearer())
        assert r.json() == {"kind": "user", "id": str(USER)}
        assert (await c.get("/api/v1/whoami")).json()["error"]["code"] == "UNAUTHENTICATED"
        users.facts = facts(status="suspended")
        r = await c.get("/api/v1/whoami", headers=bearer())
        assert (r.status_code, r.json()["error"]["code"]) == (403, "ACCOUNT_SUSPENDED")
        users.facts = facts(token_version=1)
        assert (await c.get("/api/v1/whoami", headers=bearer())).status_code == 401
        users.facts = facts(session_active=False)
        r = await c.get("/api/v1/whoami", headers=bearer(sid=uuid4()))
        assert (r.status_code, r.json()["error"]["code"]) == (401, "SESSION_ENDED")
        users.facts = None
        assert (await c.get("/api/v1/whoami", headers=bearer())).status_code == 401


async def test_roles_and_scopes() -> None:
    users, keys = Users(facts(role="traveler")), Keys()
    app, _ = identity_app(users, keys)
    jobs_key = keys.add({"jobs:run"})
    metrics_key = keys.add({"metrics:read"})
    async with client(app) as c:
        assert (await c.get("/api/v1/admins", headers=bearer())).status_code == 403
        r = await c.post("/api/v1/jobs", headers={"Authorization": f"ApiKey {jobs_key}"})
        assert r.status_code == 200
        r = await c.post("/api/v1/jobs", headers={"X-API-Key": metrics_key})
        assert (r.status_code, r.json()["error"]["code"]) == (403, "INSUFFICIENT_SCOPE")
        r = await c.get("/api/v1/admins", headers={"X-API-Key": jobs_key})
        assert r.status_code == 403  # keys have no role
        r = await c.post("/api/v1/jobs", headers=bearer())
        assert r.json()["error"]["code"] == "INSUFFICIENT_SCOPE"  # people have no scopes


async def test_api_keys_wrong_revoked_or_expired_are_refused(
    capsys: pytest.CaptureFixture[str],
) -> None:
    users, keys = Users(None), Keys()
    app, _ = identity_app(users, keys)
    good = keys.add({"jobs:run"})
    revoked = keys.add({"jobs:run"}, revoked_at=NOW)
    expired = keys.add({"jobs:run"}, expires_at=NOW)
    wrong_secret = good[:-4] + ("AAAA" if not good.endswith("AAAA") else "BBBB")
    unknown = generate_key("test").raw
    async with client(app) as c:
        capsys.readouterr()
        for key in (revoked, expired, wrong_secret, unknown, "tpm_garbage"):
            r = await c.post("/api/v1/jobs", headers={"X-API-Key": key})
            assert (r.status_code, r.json()["error"]["code"]) == (401, "UNAUTHENTICATED"), key
        assert (await c.post("/api/v1/jobs", headers={"X-API-Key": good})).status_code == 200
        assert (await c.post("/api/v1/jobs", headers={"X-API-Key": good})).status_code == 200
    log = capsys.readouterr().out
    assert good not in log and good.split("_")[-1] not in log  # never logged
    assert len(keys.touched) == 1  # last use is written at most once a minute


async def test_enforced_origin_lock_lets_working_keys_through() -> None:
    users, keys = Users(facts()), Keys()
    app, _ = identity_app(users, keys, origin_lock="enforce")
    good = keys.add({"jobs:run"})
    async with client(app) as c:
        r = await c.post("/api/v1/jobs", headers={"X-API-Key": good})
        assert r.status_code == 200
        r = await c.post("/api/v1/jobs", headers={"X-API-Key": generate_key("test").raw})
        assert r.json()["error"]["code"] == "EDGE_REQUIRED"
        r = await c.get("/api/v1/whoami", headers=bearer())
        assert r.json()["error"]["code"] == "EDGE_REQUIRED"  # people come through the edge


def test_principal_key_needs_no_database() -> None:
    auth = Authenticator(ring())
    new = generate_key("test")

    def request(**headers: str) -> Request:
        raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
        return Request({"type": "http", "headers": raw})

    assert auth.principal_key(request(**bearer())) == str(USER)
    # A key is only a claim until it was checked.
    assert auth.principal_key(request(**{"X-API-Key": new.raw})) is None
    assert auth.principal_key(request(Authorization="Bearer nonsense")) is None
    assert auth.principal_key(request()) is None


async def test_a_made_up_key_is_counted_by_address() -> None:
    users, keys = Users(facts()), Keys()
    app, _ = identity_app(users, keys, default_limits=DefaultLimits(anonymous="3/minute"))
    good = keys.add({"jobs:run"})

    @app.get("/api/v1/limited", dependencies=[Depends(default_limits)])
    async def limited() -> dict[str, str]:
        return {"ok": "yes"}

    async with client(app) as c:
        codes = [
            (
                await c.get("/api/v1/limited", headers={"X-API-Key": generate_key("test").raw})
            ).status_code
            for _ in range(4)
        ]
        assert codes == [200, 200, 200, 429]  # a new key each time does not start again
        assert (await c.post("/api/v1/jobs", headers={"X-API-Key": good})).status_code == 200


async def test_guessing_keys_is_limited_but_working_keys_are_not() -> None:
    users, keys = Users(facts()), Keys()
    app, _ = identity_app(users, keys)
    good = keys.add({"jobs:run"})
    slow = keys.add({"jobs:run"}, rate_per_minute=2)
    async with client(app) as c:
        for key in (good, slow):
            assert (await c.post("/api/v1/jobs", headers={"X-API-Key": key})).status_code == 200
        guesses = [
            (
                await c.post("/api/v1/jobs", headers={"X-API-Key": generate_key("test").raw})
            ).status_code
            for _ in range(30)
        ]
        assert set(guesses) == {401, 429}
        for _ in range(40):
            r = await c.post("/api/v1/jobs", headers={"X-API-Key": good})
            assert r.status_code == 200
        codes = [
            (await c.post("/api/v1/jobs", headers={"X-API-Key": slow})).status_code
            for _ in range(2)
        ]
        assert codes == [200, 429]  # the key's own limit
