"""Checking and storing events (N§6.2). What doesn't fit is dropped and counted by reason."""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.analytics import (
    OTHER,
    EventProps,
    EventSpec,
    ServerEvent,
    Subject,
    SubjectRef,
    VisitContext,
)
from app.modules.analytics.context import AnalyticsContext
from app.modules.analytics.models import AnalyticsDrop, AnalyticsEvent
from app.modules.analytics.schemas import EventIn
from app.modules.analytics.visits import (
    MAX_AGE,
    channel_of,
    closes_at,
    device_of,
    is_bot,
    visit_code,
)

MAX_AGE_MS = int(MAX_AGE.total_seconds() * 1000)
# Not drops: a duplicate is there already, from the browser's first try.
KEPT = frozenset({"stored", "duplicate"})


@dataclass(frozen=True)
class _Checked:
    id: UUID
    spec: EventSpec
    occurred_at: datetime
    ref: SubjectRef | None
    props: EventProps


def _dump(model: EventProps) -> dict[str, Any]:
    return model.model_dump(mode="json", exclude_none=True)


def _same(shown: Any, real: Any) -> bool:
    if isinstance(shown, Decimal) and isinstance(real, Decimal):
        return shown == real  # 50 and 50.00
    return bool(shown == real)


def web_props(spec: EventSpec, props: EventProps, facts: EventProps | None) -> dict[str, Any]:
    """The browser's properties, corrected by what the server knows. A property the page
    `shown` stays, with a mark that says whether it was still right."""
    found = _dump(props)
    if facts is None:
        return found
    for name, value in _dump(facts).items():
        if name not in spec.shown:
            found[name] = value
    for name in spec.shown:
        found[f"{name}_current"] = _same(getattr(props, name), getattr(facts, name))
    return found


def server_props(props: EventProps, facts: EventProps | None) -> dict[str, Any]:
    """The event's own properties win: they are from when it happened, the facts from now."""
    return (_dump(facts) if facts is not None else {}) | _dump(props)


class Ingest:
    def __init__(self, session: AsyncSession, ctx: AnalyticsContext) -> None:
        self.session = session
        self.ctx = ctx

    async def web(
        self, events: Sequence[EventIn], visitor: VisitContext, referrer: str | None
    ) -> None:
        """Store what a browser reports. Commits."""
        ctx = self.ctx
        if not ctx.enabled:
            ctx.count("web", "off", len(events))
            return
        now = ctx.clock().astimezone(UTC)
        if is_bot(visitor.user_agent):
            await count_drops(self.session, now.date(), "web", {"bot": len(events)})
            await self.session.commit()
            ctx.count("web", "bot", len(events))
            return
        outcomes: Counter[str] = Counter()
        checked = []
        for event in events:
            result = self._check(event, now)
            if isinstance(result, str):
                outcomes[result] += 1
            else:
                checked.append(result)
        refs = list({c.ref for c in checked if c.ref is not None})
        subjects = await self._resolve(refs, public_only=True)
        known = await self._known(checked)
        salts: dict[date, bytes] = {}
        channel, device = channel_of(referrer, ctx.own_hosts), device_of(visitor.user_agent)
        rows = []
        for item in checked:
            subject = subjects.get(item.ref) if item.ref is not None else None
            if item.spec.subject and subject is None:
                outcomes["subject"] += 1
                continue
            day = item.occurred_at.date()
            if day not in salts:
                salts[day] = await ctx.salts.get(self.session, day)
            facts = subject.facts if subject else None
            rows.append(
                _row(item.id, item.spec, item.occurred_at, subject)
                | {
                    "visit": visit_code(salts[day], visitor.address, visitor.user_agent),
                    "country": visitor.country,
                    "device": device,
                    "channel": channel,
                    "props": web_props(item.spec, item.props, facts)
                    | {
                        name: OTHER
                        for name in item.spec.known
                        if (value := getattr(item.props, name)) is not None
                        and value not in known[name]
                    },
                }
            )
        stored = await self._insert(rows)
        await count_drops(self.session, now.date(), "web", outcomes)
        await self.session.commit()
        ctx.salts.remember(salts)
        outcomes["stored"] = stored
        outcomes["duplicate"] = len(rows) - stored
        for outcome, count in outcomes.items():
            ctx.count("web", outcome, count)

    async def server(self, event: ServerEvent) -> str:
        """Store one business event in the caller's transaction and return the outcome. The id
        is new, not the host event's: nothing here points back to it."""
        spec = self.ctx.config.by_name.get(event.name)
        if spec is None or spec.source != "server" or type(event.props) is not spec.props:
            return "invalid"
        occurred_at = event.occurred_at.astimezone(UTC)
        if self.ctx.clock() >= closes_at(occurred_at.date()):
            return "late"  # the day's totals are final
        subject = None
        if spec.subject:
            if event.subject_id is None:
                return "invalid"
            ref = SubjectRef(event.subject_id)
            subject = (await self._resolve([ref], public_only=False)).get(ref)
            if subject is None:
                return "subject"
        row = _row(uuid4(), spec, occurred_at, subject)
        row["props"] = server_props(event.props, subject.facts if subject else None)
        await self._insert([row])
        return "stored"

    def _check(self, event: EventIn, now: datetime) -> _Checked | str:
        """The event, or why it is dropped."""
        spec = self.ctx.config.by_name.get(event.name)
        if spec is None or spec.source != "web":
            return "unknown"
        if event.age_ms > MAX_AGE_MS:
            return "late"
        if spec.subject is (event.subject_id is None):
            return "invalid"
        try:
            props = spec.props.model_validate(event.props)
        except ValidationError:
            return "invalid"
        ref = None
        if event.subject_id is not None:
            ref = SubjectRef(event.subject_id, getattr(props, spec.item) if spec.item else None)
        occurred_at = now - timedelta(milliseconds=event.age_ms)
        return _Checked(event.id, spec, occurred_at, ref, props)

    async def _resolve(
        self, refs: Sequence[SubjectRef], *, public_only: bool
    ) -> dict[SubjectRef, Subject]:
        if not refs:
            return {}
        return await self.ctx.subjects.resolve(self.session, refs, public_only=public_only)

    async def _known(self, checked: Sequence[_Checked]) -> dict[str, set[str]]:
        """By property: the values in these events that exist."""
        values: dict[str, set[str]] = {}
        for item in checked:
            for name in item.spec.known:
                value = getattr(item.props, name)
                values.setdefault(name, set()).update(() if value is None else (value,))
        return {
            name: await self.ctx.subjects.known(self.session, name, found) if found else set()
            for name, found in values.items()
        }

    async def _insert(self, rows: list[dict[str, Any]]) -> int:
        """How many were new: an id that is there already was sent twice."""
        if not rows:
            return 0
        stmt = insert(AnalyticsEvent).values(rows).on_conflict_do_nothing(index_elements=["id"])
        return len((await self.session.execute(stmt.returning(AnalyticsEvent.id))).all())


async def count_drops(
    session: AsyncSession, day: date, source: str, outcomes: Mapping[str, int]
) -> None:
    """Remember for the health report what was not stored: the metrics start at 0 each time the
    server does. Last in a transaction, because everyone writes to the same few rows. In one
    order, so that two calls never wait for each other."""
    dropped = sorted((why, n) for why, n in outcomes.items() if n and why not in KEPT)
    if not dropped:
        return
    stmt = insert(AnalyticsDrop).values(
        [{"day": day, "source": source, "reason": why, "events": n} for why, n in dropped]
    )
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=["day", "source", "reason"],
            set_={"events": AnalyticsDrop.events + stmt.excluded.events},
        )
    )


def _row(
    event_id: UUID, spec: EventSpec, occurred_at: datetime, subject: Subject | None
) -> dict[str, Any]:
    return {
        "id": event_id,
        "day": occurred_at.date(),
        "name": spec.name,
        "occurred_at": occurred_at,
        "source": spec.source,
        "owner_id": subject.owner_id if subject else None,
        "subject_id": subject.id if subject else None,
    }
