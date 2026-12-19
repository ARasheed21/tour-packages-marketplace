"""Tamper evidence: a hash chain over the log (A§10).

Each sealed entry's `hash` is sha256(previous hash || canonical_json(entry)), in `seq` order. A
changed, removed or reordered entry no longer matches, and neither does anything after it. The tick
publishes the head in the GitHub Actions log, so rewriting the whole chain shows too.

Session actions (signing in, password resets) stay out of the chain: retention deletes them after
90 days, which would leave holes in it.
"""

import hashlib
import json
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Row, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.audit.models import AuditChain, AuditEvent
from app.modules.audit.retention import SESSION_ACTIONS

E = AuditEvent

GENESIS = b""  # what the first entry is chained to
SEAL_LIMIT = 2000
# A transaction that started earlier can commit an entry with a lower `seq` later. Not sealing the
# newest minutes leaves it time to commit.
SETTLE = timedelta(minutes=5)
# A missing `seq` between entries younger than this may still be a transaction in flight, so
# sealing stops there. Older ones are rolled-back inserts: identity values are never reused.
GAP_WAIT = timedelta(hours=1)
VERIFY_LIMIT = 5000
VERIFY_SECONDS = 10.0
_BATCH = 500

# Everything that says what happened. Not the address and browser, which retention wipes, and not
# the hash itself. Never change this list or its encoding: every sealed hash depends on them.
COLUMNS = (
    E.seq,
    E.id,
    E.created_at,
    E.actor_id,
    E.actor_type,
    E.action,
    E.entity_type,
    E.entity_id,
    E.changes,
    E.reason,
    E.note,
    E.metadata_,
    E.request_id,
    E.source,
)


def canonical_json(row: Any) -> bytes:
    """The bytes that are hashed: sorted keys, no spaces, UTF-8, times in UTC to the
    microsecond. `row` is anything with the attributes of an AuditEvent."""
    created: datetime = row.created_at
    value = {
        "seq": row.seq,
        "id": str(row.id),
        "created_at": created.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "actor_id": None if row.actor_id is None else str(row.actor_id),
        "actor_type": row.actor_type,
        "action": row.action,
        "entity_type": row.entity_type,
        "entity_id": None if row.entity_id is None else str(row.entity_id),
        "changes": row.changes,
        "reason": row.reason,
        "note": row.note,
        "metadata": row.metadata_,
        "request_id": row.request_id,
        "source": row.source,
    }
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def chain_hash(previous: bytes | None, row: Any) -> bytes:
    return hashlib.sha256((previous or GENESIS) + canonical_json(row)).digest()


def head_of(chain: AuditChain) -> dict[str, Any]:
    """What the tick publishes: anyone can later compare it with the database."""
    return {"seq": chain.head_seq, "hash": chain.head_hash.hex() if chain.head_hash else None}


async def seal(
    sessions: async_sessionmaker[AsyncSession], now: datetime, limit: int = SEAL_LIMIT
) -> dict[str, Any]:
    """Chain the settled entries after the head, in `seq` order. Two runs at once: the second
    waits for the first and goes on from its head."""
    async with sessions() as session, session.begin():
        chain = await _chain(session, lock=True)
        rows = (
            await session.execute(
                select(*COLUMNS, E.hash).where(E.seq > chain.head_seq).order_by(E.seq).limit(limit)
            )
        ).all()
        sealed: list[dict[str, Any]] = []
        head_seq, head_hash = chain.head_seq, chain.head_hash
        previous_at: datetime | None = None
        for row in rows:
            if row.created_at >= now - SETTLE:
                break
            if row.seq != head_seq + 1 and _in_flight(now, previous_at, row.created_at):
                break
            head_seq, previous_at = row.seq, row.created_at
            if row.action in SESSION_ACTIONS:
                continue
            head_hash = chain_hash(head_hash, row)
            sealed.append({"id": row.id, "hash": head_hash})
        if head_seq != chain.head_seq:
            # The table is append-only for everything else. This ends with the transaction.
            await session.execute(text("SET LOCAL audit.maintenance = 'on'"))
            if sealed:
                await session.execute(update(E), sealed)  # by primary key, in one round trip
            chain.head_seq, chain.head_hash, chain.sealed_at = head_seq, head_hash, now
        return {"audit_sealed": len(sealed), "audit_head": head_of(chain)}


def _in_flight(now: datetime, before: datetime | None, after: datetime) -> bool:
    """A gap may still fill if either side of it is recent."""
    recent = now - GAP_WAIT
    return after > recent or (before is not None and before > recent)


async def _chain(session: AsyncSession, *, lock: bool = False) -> AuditChain:
    stmt = select(AuditChain).where(AuditChain.id == 1)
    if lock:
        stmt = stmt.with_for_update()
    chain = (await session.scalars(stmt.execution_options(populate_existing=True))).one()
    return chain


async def head(session: AsyncSession) -> dict[str, Any]:
    return head_of(await _chain(session))


@dataclass(frozen=True)
class Verdict:
    ok: bool
    checked: int
    first_bad_seq: int | None
    next_from_seq: int | None  # call again from here; null when done or a mismatch was found
    head_seq: int


async def verify(
    session: AsyncSession,
    from_seq: int | None = None,
    limit: int = VERIFY_LIMIT,
    seconds: float = VERIFY_SECONDS,
    clock: Callable[[], float] = time.monotonic,
) -> Verdict:
    """Recompute the chain from the anchor (or from `from_seq`, which an earlier call returned)
    to the head, at most `limit` entries or `seconds` per call."""
    deadline = clock() + seconds
    chain = await _chain(session)
    start, previous = chain.anchor_seq, chain.anchor_hash
    if from_seq is not None and from_seq > start:
        # Chained to the last sealed entry at or before it, which the earlier call checked.
        last = (
            await session.execute(
                select(E.seq, E.hash)
                .where(E.seq > start, E.seq <= from_seq, E.hash.is_not(None))
                .order_by(E.seq.desc())
                .limit(1)
            )
        ).first()
        start = from_seq
        if last is not None:
            previous = last.hash

    def verdict(checked: int, bad: int | None = None, next_from: int | None = None) -> Verdict:
        return Verdict(bad is None, checked, bad, next_from, chain.head_seq)

    checked = 0
    after = start
    while after < chain.head_seq:
        if checked >= limit or clock() >= deadline:
            return verdict(checked, next_from=after)
        batch: Sequence[Row[Any]] = (
            await session.execute(
                select(*COLUMNS, E.hash)
                .where(E.seq > after, E.seq <= chain.head_seq)
                .order_by(E.seq)
                .limit(min(_BATCH, limit - checked))
            )
        ).all()
        if not batch:
            break
        for row in batch:
            after = row.seq
            if row.action in SESSION_ACTIONS:
                if row.hash is not None:  # moved into the chain's place
                    return verdict(checked, row.seq)
                continue
            checked += 1
            expected = chain_hash(previous, row)
            if row.hash != expected:
                return verdict(checked, row.seq)
            previous = expected
    # Entries removed or rewritten at the end leave the head pointing elsewhere.
    if (previous or None) != chain.head_hash:
        return verdict(checked, chain.head_seq)
    return verdict(checked)
