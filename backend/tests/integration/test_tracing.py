"""Traces through the real app: database queries, events and jobs."""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from opentelemetry.trace import StatusCode
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from uuid6 import uuid7

from app.contracts.events import Recipient, TourApprovedData
from app.core.clock import utc_now
from app.core.config import get_settings
from app.core.db import create_engine_from_settings
from app.core.jobs import Job, run_jobs
from app.core.outbox import OutboxEvent, publish
from app.gateway.tracing import span
from tests.conftest import Drain
from tests.tracing import Spans

PRIVATE = "mona@example.com"


@pytest.fixture
async def traced(migrated_db: str, spans: Spans) -> AsyncIterator[AsyncEngine]:
    engine = create_engine_from_settings(get_settings())
    async with engine.connect():  # so that connecting is not in the traces
        pass
    spans_before = spans.names()
    assert spans_before == []  # nothing asked for it: no trace of its own
    yield engine
    await engine.dispose()


async def test_queries_are_named_and_hold_no_values(traced: AsyncEngine, spans: Spans) -> None:
    with span("work"):
        async with traced.connect() as conn:
            await conn.execute(select(OutboxEvent.id).where(OutboxEvent.type == PRIVATE))
            await conn.execute(text(f"SELECT '{PRIVATE}'"))
            await conn.execute(text("UPDATE users SET name = name WHERE false"))
            await conn.execute(text("WITH x AS (SELECT 1) SELECT * FROM x"))
    assert spans.names() == ["SELECT event_outbox", "SELECT", "UPDATE users", "WITH x", "work"]
    work = spans.one("work")
    query = spans.one("SELECT event_outbox")
    assert query.parent is not None and query.parent.span_id == work.context.span_id
    assert PRIVATE not in spans.text()


async def test_a_refused_query_leaves_its_code(traced: AsyncEngine, spans: Spans) -> None:
    with span("work"):
        async with traced.connect() as conn:
            with pytest.raises(DBAPIError):
                await conn.execute(text(f"SELECT CAST('{PRIVATE}' AS integer)"))
    query = spans.one("SELECT")
    assert query.status.status_code is StatusCode.ERROR
    assert query.attributes is not None
    assert query.attributes["db.response.status_code"] == "22P02"
    assert PRIVATE not in spans.text()


async def test_a_query_that_was_cancelled_still_ends(traced: AsyncEngine, spans: Spans) -> None:
    """The database hangs, or the visitor left: those are the traces somebody needs."""
    with span("work"):
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.1), traced.connect() as conn:
                await conn.execute(text("SELECT pg_sleep(5)"))
        async with traced.connect() as conn:
            await conn.execute(text("SELECT 1 FROM users"))
    assert spans.one("SELECT").status.status_code is StatusCode.ERROR
    after = spans.one("SELECT users")  # what comes next is not inside the one that hung
    assert after.parent is not None
    assert after.parent.span_id == spans.one("work").context.span_id


async def test_waiting_for_a_new_connection_shows(migrated_db: str, spans: Spans) -> None:
    """Neon needs a moment to wake up."""
    engine = create_engine_from_settings(get_settings())
    with span("work"):
        async with engine.connect():
            pass
    await engine.dispose()
    assert "connect to database" in spans.names()
    assert "tpm:tpm" not in spans.text()


async def _publish(session: AsyncSession) -> None:
    provider = Recipient(user_id=uuid7(), email=PRIVATE, name="Nile Tours")
    data = TourApprovedData(tour_id=uuid7(), tour_title="Alps", provider=provider)
    await publish(session, data, actor_id=None)
    await session.commit()


async def test_an_event_leads_back_to_its_request(
    client: AsyncClient, db_session: AsyncSession, drain: Drain, spans: Spans, outbox: Any
) -> None:
    from app.gateway.state import request_id_ctx

    token = request_id_ctx.set("req_abc")
    with span("request"):
        await _publish(db_session)
    request_id_ctx.reset(token)
    await drain()
    event = spans.one("event TourApproved")
    [link] = event.links
    assert link.context.span_id == spans.one("request").context.span_id
    assert event.attributes is not None and event.attributes["request_id"] == "req_abc"
    assert PRIVATE not in spans.text()


async def test_the_line_about_a_failed_event_names_its_request(
    app: FastAPI,
    client: AsyncClient,
    db_session: AsyncSession,
    drain: Drain,
    outbox: Any,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from app.gateway.state import request_id_ctx

    async def broken(*_: object) -> None:
        raise ValueError(PRIVATE)

    app.state.outbox_relay.subscribe("TourApproved", broken)
    token = request_id_ctx.set("req_abc")
    await _publish(db_session)
    request_id_ctx.reset(token)
    capsys.readouterr()
    await drain()
    [line] = [x for x in capsys.readouterr().out.splitlines() if '"event_failed"' in x]
    assert json.loads(line)["caused_by"] == "req_abc"


async def test_events_from_before_have_no_link(
    db_session: AsyncSession, drain: Drain, spans: Spans, outbox: Any
) -> None:
    """Saved by the version before this one, or damaged."""
    await _publish(db_session)
    row = (await db_session.scalars(select(OutboxEvent))).one()
    row.payload = {k: v for k, v in row.payload.items() if k != "trace_parent"}
    for payload in ([], {"trace_parent": 5, "correlation_id": 5}):
        db_session.add(
            OutboxEvent(id=uuid7(), type="TourApproved", version=1, payload=payload)  # type: ignore[arg-type]
        )
    await db_session.commit()
    done = await drain()
    assert done["outbox"] == 3
    assert all(not s.links for s in spans.all() if s.name == "event TourApproved")


async def test_each_job_is_a_part_of_the_run(spans: Spans) -> None:
    async def fine(_: float) -> int:
        return 1

    async def boom(_: float) -> int:
        raise RuntimeError(PRIVATE)

    with span("tick"):
        await run_jobs([Job("a", fine), Job("b", boom)])
    assert spans.one("job a").status.status_code is StatusCode.UNSET
    assert spans.one("job b").status.status_code is StatusCode.ERROR
    assert PRIVATE not in spans.text()


async def test_a_real_page_is_one_trace(app: FastAPI, client: AsyncClient, spans: Spans) -> None:
    await client.get("/api/v1/tours", params={"date_from": str((utc_now() + timedelta(1)).date())})
    assert spans.one("GET /api/v1/tours").parent is None
