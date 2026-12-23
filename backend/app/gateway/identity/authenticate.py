"""`authenticate` and `require` (GW§7.1): who is calling, checked against live facts.

`Authorization: Bearer <jwt>` is a person (or a legacy token in its last minutes);
`Authorization: ApiKey <key>` or `X-API-Key: <key>` is a machine. Suspension, a new password
and an ended session take effect at the next request, because the facts are read each time."""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from fastapi import Depends, Request

from app.gateway.client import client_ip
from app.gateway.errors import GatewayError
from app.gateway.identity import api_keys
from app.gateway.identity.principal import AuthMethod, Principal
from app.gateway.identity.tokens import Claims, KeyRing, TokenInvalid
from app.gateway.ports import ApiKeyStore, PrincipalLoader, UserFacts
from app.gateway.ratelimit import RateLimiter, RatePolicy
from app.gateway.runtime import gateway_of

TOUCH_EVERY = timedelta(minutes=1)
# Keys that did not work lately, per address. Each one costs a database lookup.
UNKNOWN_KEYS = RatePolicy("api-key-unknown", "30/minute")
KNOWN_FOR = timedelta(minutes=10)
_CHECKED = "gateway_api_key"  # in the request's state: the key was checked, and its facts


class SessionEnded(GatewayError):
    def __init__(self) -> None:
        super().__init__("SESSION_ENDED", "This sign-in was ended. Please sign in again.", 401)


class AccountSuspended(GatewayError):
    def __init__(self) -> None:
        super().__init__("ACCOUNT_SUSPENDED", "This account is suspended.", 403)


class InsufficientScope(GatewayError):
    def __init__(self) -> None:
        super().__init__("INSUFFICIENT_SCOPE", "This API key may not do this.", 403)


class Forbidden(GatewayError):
    def __init__(self) -> None:
        super().__init__("FORBIDDEN", "You do not have permission to perform this action.", 403)


@dataclass(frozen=True)
class Credentials:
    scheme: Literal["bearer", "api_key"]
    value: str


def credentials_of(request: Request) -> Credentials | None:
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    value = value.strip()
    if scheme.lower() == "bearer" and value:
        return Credentials("bearer", value)
    if scheme.lower() == "apikey" and value:
        return Credentials("api_key", value)
    if key := request.headers.get("x-api-key", "").strip():
        return Credentials("api_key", key)
    return None


class Authenticator:
    def __init__(
        self,
        ring: KeyRing,
        users: PrincipalLoader | None = None,
        keys: ApiKeyStore | None = None,
        *,
        key_brand: str = api_keys.KEY_BRAND,
        suspended_status: str = "suspended",
    ) -> None:
        self.ring = ring
        self.users = users
        self.keys = keys
        self.key_brand = key_brand
        self.suspended_status = suspended_status
        self._touched: dict[UUID, datetime] = {}
        self._known: dict[UUID, tuple[str, datetime]] = {}  # keys that worked: hash and when

    # --- without a database read: limits and idempotency -----------------------------------

    def principal_key(self, request: Request) -> str | None:
        found = credentials_of(request)
        if found is None:
            return None
        if found.scheme == "api_key":
            # Only once `check_api_key` accepted it. Before that it is a claim anyone can make up,
            # and the caller is counted by address.
            checked: api_keys.ApiKeyFacts | None = request.scope.get("state", {}).get(_CHECKED)
            return f"key:{checked.id}" if checked else None
        try:
            return str(self.ring.verify(found.value).sub)
        except GatewayError:
            return None

    # --- the full check -----------------------------------------------------------------------

    async def authenticate(self, request: Request) -> Principal:
        found = credentials_of(request)
        if found is None:
            raise TokenInvalid()
        if found.scheme == "api_key":
            principal = key_principal(await self.check_api_key(request, found.value))
        else:
            claims = self.ring.verify(found.value)
            if self.users is None:
                raise TokenInvalid()
            user = await self.users.load_user(claims.sub, claims.session_id)
            principal = self.check_user(claims, user)
        remember(request, principal)
        return principal

    def check_user(self, claims: Claims, facts: UserFacts | None) -> Principal:
        """The checks every signed-in request passes. Apps that load the user themselves (to
        hand an ORM object to their routes) call this with the facts they read."""
        if facts is None:
            raise TokenInvalid()  # deleted
        if facts.status == self.suspended_status:
            raise AccountSuspended()
        if int(claims.extra.get("ver", 0)) != facts.token_version:
            raise TokenInvalid()  # a new password or a suspension ended every session
        if claims.session_id is not None and not facts.session_active:
            raise SessionEnded()
        method: AuthMethod = (
            facts.session_method  # type: ignore[assignment]
            if facts.session_method in ("password", "google")
            else "token"
        )
        return Principal(
            kind="user",
            id=facts.id,
            role=facts.role,
            session_id=claims.session_id,
            auth_method=method,
        )

    async def check_api_key(self, request: Request, raw: str) -> api_keys.ApiKeyFacts:
        """The one way in for a key: limits guesses per address, checks the key, applies the
        key's own limit, and notes the key for the access log. Once per request."""
        state = request.scope.setdefault("state", {})
        done: api_keys.ApiKeyFacts | None = state.get(_CHECKED)
        if done is not None:
            return done
        limiter: RateLimiter | None = getattr(request.app.state, "rate_limiter", None)
        now = datetime.now(UTC)
        digest = api_keys.hash_key(raw)
        known = any(h == digest and now - at < KNOWN_FOR for h, at in self._known.values())
        if limiter is not None and not known:
            await limiter.hit(UNKNOWN_KEYS, client_ip(request), request=request)
        facts = await self.api_key_facts(raw, now=now)
        self._known[facts.id] = (digest, now)
        state[_CHECKED] = facts
        remember(request, key_principal(facts))
        if limiter is not None and facts.rate_per_minute:
            policy = RatePolicy("api-key", f"{facts.rate_per_minute}/minute")
            await limiter.hit(policy, str(facts.id), request=request)
        return facts

    async def api_key_facts(self, raw: str, *, now: datetime | None = None) -> api_keys.ApiKeyFacts:
        moment = now or datetime.now(UTC)
        prefix = api_keys.prefix_of(raw, self.key_brand)
        if prefix is None or self.keys is None:
            raise TokenInvalid()
        facts = await self.keys.find(prefix)
        # Hash even when nothing was found, so both answers take as long.
        matched = api_keys.matches(raw, facts) if facts else api_keys.matches(raw, _NO_KEY)
        if facts is None or not matched or not api_keys.usable(facts, moment):
            raise TokenInvalid()
        last = self._touched.get(facts.id)
        if last is None or moment - last >= TOUCH_EVERY:
            self._touched[facts.id] = moment
            await self.keys.touch(facts.id, moment)
        return facts

    async def accepts_direct(self, request: Request) -> bool:
        """For the origin lock: a direct call with a working API key is let through."""
        found = credentials_of(request)
        if found is None or found.scheme != "api_key":
            return False
        try:
            await self.check_api_key(request, found.value)
        except GatewayError:
            return False
        return True


def key_principal(facts: api_keys.ApiKeyFacts) -> Principal:
    return Principal(kind="api_key", id=facts.id, scopes=facts.scopes, auth_method="api_key")


_NO_KEY = api_keys.ApiKeyFacts(id=UUID(int=0), prefix="", key_hash="0" * 64, scopes=frozenset())


def remember(request: Request, principal: Principal) -> None:
    """For the access log and the audit context."""
    request.state.principal = principal
    request.state.principal_kind = principal.kind
    if principal.kind == "user":
        request.state.user_id = principal.id
    elif principal.kind == "api_key":
        request.state.api_key_id = str(principal.id)


def authenticator_of(request: Request) -> Authenticator:
    gateway = gateway_of(request)
    found: Authenticator | None = gateway.authenticator if gateway is not None else None
    if found is None:
        raise RuntimeError("install_gateway was given no authenticator")
    return found


async def authenticate(request: Request) -> Principal:
    """A route dependency: the caller, or 401."""
    return await authenticator_of(request).authenticate(request)


def require(
    *,
    roles: Collection[str] | None = None,
    scopes: Collection[str] | None = None,
    kinds: Collection[str] | None = None,
) -> Any:
    """A route dependency that answers with the Principal once it passes every condition:
    a user with one of `roles`, or an API key holding all of `scopes`."""

    async def _require(request: Request) -> Principal:
        principal = await authenticate(request)
        if kinds is not None and principal.kind not in kinds:
            raise Forbidden()
        if roles is not None and (principal.kind != "user" or principal.role not in roles):
            raise Forbidden()
        if scopes is not None and not set(scopes) <= principal.scopes:
            raise InsufficientScope()
        return principal

    return Depends(_require)
