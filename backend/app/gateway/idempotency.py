"""Idempotency-Key with replay (GW§6.8): a repeated POST gets the first answer again, exactly.

The route lists `idempotent("scope")` in its dependencies. The begin step runs in its own short
transaction, so the route's own transaction is unchanged. The answer is captured by the
IdempotencyCapture step and stored; a 5xx, and a refusal such as 401, 403, 422 or 429, drops the
record, so the client may retry. Records are per principal: nobody can replay another caller's
answer."""

import asyncio
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal, Protocol

import structlog
from fastapi import Depends, Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.gateway.clock import Clock, utc_now
from app.gateway.errors import GatewayError
from app.gateway.metrics import GatewayMetrics
from app.gateway.runtime import gateway_of
from app.gateway.state import remaining_budget

log = structlog.get_logger("gateway")

HANDLE_KEY = "gateway_idempotency"
MAX_STORED_BODY = 256 * 1024
MAX_STORED_REFUSAL = 4 * 1024
# The request did not run, or was refused before it did anything: the same key may try again.
_NOT_KEPT = frozenset({401, 403, 422, 429})
MAX_RECORDS_PER_PRINCIPAL = 500
_KEPT_HEADERS = ("location",)
# Storing or dropping a record must not keep a connection busy when the database is stuck. A
# record that stays `running` can be taken over soon after the request's own time is up.
SETTLE_SECONDS = 5
_settling: set[asyncio.Task[None]] = set()


@dataclass(frozen=True)
class Stored:
    status: int
    body: Any
    headers: dict[str, str]


@dataclass(frozen=True)
class Begin:
    """What begin found: `new` (run the route), `replay`, `mismatch` or `running`."""

    outcome: Literal["new", "replay", "mismatch", "running"]
    stored: Stored | None = None


@dataclass(frozen=True)
class RecordId:
    principal: str
    scope: str
    key: str


class IdempotencyStore(Protocol):
    async def begin(
        self, record: RecordId, request_hash: str, locked_until: datetime, expires_at: datetime
    ) -> Begin: ...

    async def finish(self, record: RecordId, stored: Stored) -> None: ...

    async def drop(self, record: RecordId) -> None: ...


class SqlIdempotencyStore:
    """`idempotency_records` in Postgres (docs/gateway/schema.sql)."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        clock: Clock = utc_now,
        max_records: int = MAX_RECORDS_PER_PRINCIPAL,
    ) -> None:
        self.sessions = sessions
        self.clock = clock
        self.max_records = max_records

    async def begin(
        self, record: RecordId, request_hash: str, locked_until: datetime, expires_at: datetime
    ) -> Begin:
        ids = {"principal": record.principal, "scope": record.scope, "key": record.key}
        now = self.clock()
        async with self.sessions() as session:
            inserted = (
                await session.execute(
                    text("""
                        INSERT INTO idempotency_records
                            (principal, scope, key, request_hash, state, locked_until,
                             created_at, expires_at)
                        VALUES (:principal, :scope, :key, :hash, 'running', :locked_until,
                                :now, :expires_at)
                        ON CONFLICT DO NOTHING
                        RETURNING 1
                    """),
                    ids
                    | {
                        "hash": request_hash,
                        "locked_until": locked_until,
                        "now": now,
                        "expires_at": expires_at,
                    },
                )
            ).first()
            if inserted:
                await self._forget_oldest(session, record.principal)
                await session.commit()
                return Begin("new")
            # Expired, or a run that died without finishing: take the record over.
            taken = (
                await session.execute(
                    text("""
                        UPDATE idempotency_records
                        SET request_hash = :hash, state = 'running', status = NULL, body = NULL,
                            headers = NULL, locked_until = :locked_until, created_at = :now,
                            expires_at = :expires_at
                        WHERE principal = :principal AND scope = :scope AND key = :key
                          AND (expires_at <= :now
                               OR (state = 'running' AND locked_until <= :now))
                        RETURNING 1
                    """),
                    ids
                    | {
                        "hash": request_hash,
                        "locked_until": locked_until,
                        "now": now,
                        "expires_at": expires_at,
                    },
                )
            ).first()
            if taken:
                await session.commit()
                return Begin("new")
            row = (
                await session.execute(
                    text("""
                        SELECT request_hash, state, status, body, headers
                        FROM idempotency_records
                        WHERE principal = :principal AND scope = :scope AND key = :key
                    """),
                    ids,
                )
            ).first()
            await session.commit()
        if row is None:  # removed in between: a rare race, the client may simply retry
            return Begin("running")
        if row.request_hash != request_hash:
            return Begin("mismatch")
        if row.state != "done":
            return Begin("running")
        return Begin("replay", Stored(row.status, row.body, dict(row.headers or {})))

    async def _forget_oldest(self, session: AsyncSession, principal: str) -> None:
        """Keep each caller's newest records only, so nobody can fill the database."""
        await session.execute(
            text("""
                DELETE FROM idempotency_records WHERE ctid IN (
                    SELECT ctid FROM idempotency_records
                    WHERE principal = :principal
                    ORDER BY created_at DESC OFFSET :kept
                )
            """),
            {"principal": principal, "kept": self.max_records},
        )

    async def finish(self, record: RecordId, stored: Stored) -> None:
        async with self.sessions() as session:
            await session.execute(
                text("""
                    UPDATE idempotency_records
                    SET state = 'done', status = :status, body = CAST(:body AS jsonb),
                        headers = CAST(:headers AS jsonb), locked_until = NULL
                    WHERE principal = :principal AND scope = :scope AND key = :key
                """),
                {
                    "principal": record.principal,
                    "scope": record.scope,
                    "key": record.key,
                    "status": stored.status,
                    "body": json.dumps(stored.body),
                    "headers": json.dumps(stored.headers),
                },
            )
            await session.commit()

    async def drop(self, record: RecordId) -> None:
        async with self.sessions() as session:
            await session.execute(
                text("""
                    DELETE FROM idempotency_records
                    WHERE principal = :principal AND scope = :scope AND key = :key
                      AND state = 'running'
                """),
                {"principal": record.principal, "scope": record.scope, "key": record.key},
            )
            await session.commit()

    async def cleanup(self, limit: int = 5000) -> int:
        """Remove expired records, at most `limit` at a time."""
        async with self.sessions() as session:
            result = await session.execute(
                text("""
                    DELETE FROM idempotency_records WHERE ctid IN (
                        SELECT ctid FROM idempotency_records WHERE expires_at <= :now LIMIT :n
                    )
                """),
                {"now": self.clock(), "n": limit},
            )
            await session.commit()
        return int(getattr(result, "rowcount", 0) or 0)


class IdempotentReplay(Exception):
    """Raised by the dependency to answer with the stored response instead of the route."""

    def __init__(self, stored: Stored) -> None:
        super().__init__("replay")
        self.stored = stored


async def replay_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, IdempotentReplay)
    request.scope.setdefault("state", {})["idempotent_replay"] = True
    gateway = gateway_of(request)
    if gateway is not None:
        gateway.metrics.replayed()
    headers = dict(exc.stored.headers) | {"Idempotent-Replayed": "true"}
    return JSONResponse(exc.stored.body, status_code=exc.stored.status, headers=headers)


def request_hash(method: str, route: str, body: bytes) -> str:
    """Method, route and the body; JSON bodies in a canonical form, so key order and spacing do
    not matter."""
    try:
        canonical = json.dumps(json.loads(body), sort_keys=True, separators=(",", ":"))
        data = canonical.encode()
    except ValueError:
        data = body
    digest = hashlib.sha256()
    for part in (method.encode(), route.encode(), data):
        digest.update(len(part).to_bytes(8, "big") + part)
    return digest.hexdigest()


IdempotencyKeyHeader = Annotated[
    str | None,
    Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=255,
        pattern=r"^[\x21-\x7e]+$",
        description="Any unique value per intended action (a UUID is fine). A repeated request "
        "with the same key gets the first answer again, with `Idempotent-Replayed: true`.",
    ),
]


def idempotent(
    scope: str,
    ttl: timedelta = timedelta(hours=24),
    *,
    required: bool = False,
) -> Any:
    """A route dependency for POST routes. Only for a signed-in caller: without one the route
    runs as if no key had been sent (it refuses them anyway)."""

    async def _idempotent(request: Request, idempotency_key: IdempotencyKeyHeader = None) -> None:
        if idempotency_key is None:
            if required:
                raise GatewayError(
                    "IDEMPOTENCY_KEY_REQUIRED", "Send an Idempotency-Key header.", 400
                )
            return
        gateway = gateway_of(request)
        store: IdempotencyStore | None = gateway.idempotency if gateway else None
        principal = gateway.principal_key(request) if gateway else None
        if gateway is None or store is None or principal is None:
            return
        record = RecordId(principal, scope, idempotency_key)
        route = getattr(request.scope.get("route"), "path", request.url.path)
        hashed = request_hash(request.method, route, await request.body())
        now = utc_now()
        budget = remaining_budget() or gateway.config.request_budget_seconds
        found = await store.begin(record, hashed, now + timedelta(seconds=budget + 5), now + ttl)
        if found.outcome == "new":
            request.scope.setdefault("state", {})[HANDLE_KEY] = (store, record)
            return
        gateway.metrics.rejected("idempotency")
        if found.outcome == "replay" and found.stored is not None:
            raise IdempotentReplay(found.stored)
        if found.outcome == "mismatch":
            raise GatewayError(
                "IDEMPOTENCY_KEY_REUSED",
                "This Idempotency-Key was already used for a different request.",
                422,
            )
        raise GatewayError(
            "IDEMPOTENCY_IN_PROGRESS",
            "A request with this Idempotency-Key is still running.",
            409,
            headers={"Retry-After": "1"},
        )

    _idempotent.gateway_idempotent = scope  # type: ignore[attr-defined]
    return Depends(_idempotent)


class IdempotencyCapture:
    """Keeps the answer of a request whose key was begun, then stores or drops the record."""

    def __init__(self, app: ASGIApp, metrics: GatewayMetrics | None = None) -> None:
        self.app = app
        self.metrics = metrics

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        status = 0
        headers: dict[str, str] = {}
        body = bytearray()
        too_big = False

        async def capturing_send(message: Message) -> None:
            nonlocal status, too_big
            if HANDLE_KEY in scope.get("state", {}):
                if message["type"] == "http.response.start":
                    status = message["status"]
                    for key, value in message.get("headers", []):
                        name = key.decode("latin-1").lower()
                        if name in _KEPT_HEADERS or name == "content-type":
                            headers[name] = value.decode("latin-1")
                elif message["type"] == "http.response.body" and not too_big:
                    body.extend(message.get("body", b""))
                    too_big = len(body) > MAX_STORED_BODY
            await send(message)

        try:
            await self.app(scope, receive, capturing_send)
        except asyncio.CancelledError:
            # The time is up, or the caller left: nobody waits for this as well.
            task = asyncio.create_task(_settle(scope, None))
            _settling.add(task)
            task.add_done_callback(_settling.discard)
            raise
        except BaseException:
            await _settle(scope, None)
            raise
        stored = None
        json_answer = headers.pop("content-type", "").startswith("application/json")
        if status >= 400 and (status in _NOT_KEPT or len(body) > MAX_STORED_REFUSAL):
            await _settle(scope, None)
            return
        if 0 < status < 500 and not too_big and (json_answer or not body):
            try:
                stored = Stored(status, json.loads(body) if body else None, headers)
            except ValueError:
                stored = None
        await _settle(scope, stored)


async def _settle(scope: Scope, stored: Stored | None) -> None:
    handle = scope.get("state", {}).pop(HANDLE_KEY, None)
    if handle is None:
        return
    store, record = handle
    try:
        async with asyncio.timeout(SETTLE_SECONDS):
            if stored is None:
                await store.drop(record)
            else:
                await store.finish(record, stored)
    except Exception as exc:  # the answer is sent; a stale record times out by itself
        log.warning("idempotency_settle_failed", error=type(exc).__name__)
