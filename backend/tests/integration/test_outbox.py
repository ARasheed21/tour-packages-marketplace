"""The transactional outbox: publish() and the wake-up (spec D§7.3, D§9.5)."""

import asyncio
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from sqlalchemy.orm import Session

import app.core.outbox as outbox_module
from app.contracts.events import (
    BookingCreatedData,
    BookingSummary,
    Envelope,
    Recipient,
    TourApprovedData,
)
from app.core.outbox import OutboxEvent, OutboxStatus, install_wakeup, publish
from app.gateway import request_id_ctx
from app.models_registry import Base


def _recipient() -> Recipient:
    return Recipient(user_id=uuid4(), email="p@example.com", name="Pat")


def _tour_approved() -> TourApprovedData:
    return TourApprovedData(tour_id=uuid4(), tour_title="Alps", provider=_recipient())


def _booking_created() -> BookingCreatedData:
    return BookingCreatedData(
        booking=BookingSummary(
            booking_id=uuid4(),
            tour_id=uuid4(),
            tour_title="Alps",
            tour_date=date(2027, 1, 2),
            travelers=2,
            total_price=Decimal("150.00"),
        ),
        provider=_recipient(),
    )


async def _rows(session: AsyncSession) -> list[OutboxEvent]:
    return list((await session.scalars(select(OutboxEvent))).all())


async def test_publish_then_commit_leaves_one_pending_row(db_session: AsyncSession) -> None:
    actor = uuid4()
    event_id = await publish(db_session, _booking_created(), actor_id=actor, dedupe_key="k1")
    await db_session.commit()

    [row] = await _rows(db_session)
    assert row.id == event_id
    assert (row.type, row.version, row.status, row.attempts) == (
        "BookingCreated",
        1,
        OutboxStatus.pending,
        0,
    )
    assert row.dedupe_key == "k1"
    assert row.processed_at is None and row.last_error is None
    envelope = Envelope.model_validate(row.payload)
    assert envelope.id == event_id
    assert envelope.type == "BookingCreated"
    assert envelope.actor_id == actor
    assert envelope.dedupe_key == "k1"
    assert envelope.data["booking"]["total_price"] == "150.00"
    assert envelope.data["booking"]["tour_date"] == "2027-01-02"


async def test_publish_then_rollback_leaves_nothing(db_session: AsyncSession) -> None:
    await publish(db_session, _tour_approved(), actor_id=None)
    await db_session.flush()
    assert len(await _rows(db_session)) == 1
    await db_session.rollback()
    assert await _rows(db_session) == []


async def test_publish_in_a_rolled_back_savepoint_leaves_nothing(db_session: AsyncSession) -> None:
    nested = await db_session.begin_nested()
    await publish(db_session, _tour_approved(), actor_id=None)
    await db_session.flush()
    await nested.rollback()
    assert await _rows(db_session) == []


async def test_same_dedupe_key_publishes_once(db_session: AsyncSession) -> None:
    first = await publish(db_session, _tour_approved(), actor_id=None, dedupe_key="same")
    second = await publish(db_session, _tour_approved(), actor_id=None, dedupe_key="same")
    await db_session.commit()
    assert first is not None
    assert second is None
    assert len(await _rows(db_session)) == 1


async def test_without_dedupe_key_every_publish_is_new(db_session: AsyncSession) -> None:
    await publish(db_session, _tour_approved(), actor_id=None)
    await publish(db_session, _tour_approved(), actor_id=None)
    await db_session.commit()
    assert len(await _rows(db_session)) == 2


async def test_unknown_data_model_is_refused(db_session: AsyncSession) -> None:
    with pytest.raises(ValueError, match="Recipient"):
        await publish(db_session, _recipient(), actor_id=None)


async def test_correlation_id_and_actor_come_from_the_request(
    app_with_echo_route: FastAPI, client: AsyncClient, db_session: AsyncSession
) -> None:
    actor = uuid4()

    @app_with_echo_route.post("/_test/publish")
    async def publish_route() -> dict[str, str]:
        await publish(db_session, _tour_approved(), actor_id=actor)
        await db_session.commit()
        return {}

    r = await client.post("/_test/publish", headers={"X-Request-ID": "req-abc"})
    assert r.status_code == 200
    [row] = await _rows(db_session)
    envelope = Envelope.model_validate(row.payload)
    assert envelope.correlation_id == "req-abc"
    assert envelope.actor_id == actor


async def test_correlation_id_is_none_outside_a_request(db_session: AsyncSession) -> None:
    assert request_id_ctx.get() is None
    await publish(db_session, _tour_approved(), actor_id=None)
    await db_session.commit()
    [row] = await _rows(db_session)
    assert Envelope.model_validate(row.payload).correlation_id is None


async def test_envelope_id_is_a_uuid7(db_session: AsyncSession) -> None:
    event_id = await publish(db_session, _tour_approved(), actor_id=None)
    assert isinstance(event_id, UUID) and event_id.version == 7


@pytest.fixture
def wakeup() -> Iterator[asyncio.Event]:
    previous = outbox_module._wakeup_target  # noqa: SLF001
    event = asyncio.Event()
    install_wakeup(event)
    yield event
    outbox_module._wakeup_target = previous  # noqa: SLF001


async def test_wakeup_is_set_after_a_commit_that_published(
    wakeup: asyncio.Event, db_session: AsyncSession
) -> None:
    await publish(db_session, _tour_approved(), actor_id=None)
    assert not wakeup.is_set()  # not before the commit
    await db_session.commit()
    assert wakeup.is_set()


async def test_wakeup_is_not_set_after_a_commit_that_did_not_publish(
    wakeup: asyncio.Event, db_session: AsyncSession
) -> None:
    await db_session.execute(select(func.count()).select_from(OutboxEvent))
    await db_session.commit()
    assert not wakeup.is_set()


async def test_wakeup_flag_is_cleared_so_the_next_commit_does_not_wake(
    wakeup: asyncio.Event, db_session: AsyncSession
) -> None:
    await publish(db_session, _tour_approved(), actor_id=None)
    await db_session.commit()
    wakeup.clear()
    await db_session.commit()
    assert not wakeup.is_set()


async def test_wakeup_is_not_set_after_a_rollback(
    wakeup: asyncio.Event, db_session: AsyncSession
) -> None:
    await publish(db_session, _tour_approved(), actor_id=None)
    await db_session.rollback()
    assert not wakeup.is_set()
    await db_session.commit()
    assert not wakeup.is_set()  # the flag went with the rolled-back transaction


async def test_installing_twice_registers_one_listener_and_targets_the_latest(
    wakeup: asyncio.Event,
) -> None:
    second = asyncio.Event()
    install_wakeup(second)
    install_wakeup(second)
    assert outbox_module._wakeup_target is second  # noqa: SLF001
    assert event.contains(Session, "after_commit", outbox_module._after_commit)  # noqa: SLF001
    assert event.contains(
        Session,
        "after_transaction_end",
        outbox_module._after_transaction_end,  # noqa: SLF001
    )


async def test_releasing_a_savepoint_does_not_wake_before_the_outer_commit(
    wakeup: asyncio.Event, db_session: AsyncSession
) -> None:
    async with db_session.begin_nested():
        await publish(db_session, _tour_approved(), actor_id=None)
    assert not wakeup.is_set()  # the savepoint was released, nothing is committed
    await db_session.commit()
    assert wakeup.is_set()


async def test_outer_rollback_after_a_released_savepoint_never_wakes(
    wakeup: asyncio.Event, db_session: AsyncSession
) -> None:
    async with db_session.begin_nested():
        await publish(db_session, _tour_approved(), actor_id=None)
    await db_session.rollback()
    await db_session.commit()
    assert not wakeup.is_set()


async def test_closing_a_session_without_commit_clears_the_flag(
    wakeup: asyncio.Event, engine: AsyncEngine
) -> None:
    async with AsyncSession(engine) as session:
        await publish(session, _tour_approved(), actor_id=None)
        await session.close()
        assert "published" not in session.info
        await session.commit()
    assert not wakeup.is_set()


async def test_create_app_installs_a_wakeup(app: FastAPI) -> None:
    assert isinstance(app.state.notification_wakeup, asyncio.Event)
    assert outbox_module._wakeup_target is app.state.notification_wakeup  # noqa: SLF001


async def test_models_match_the_migrations(engine: AsyncEngine) -> None:
    def diff(sync_conn: object) -> list[object]:
        ctx = MigrationContext.configure(sync_conn, opts={"compare_type": True})  # type: ignore[arg-type]
        return list(compare_metadata(ctx, Base.metadata))

    async with engine.connect() as conn:
        found = await conn.run_sync(diff)
    # tours.cancellation_policy isn't read any more. The next release drops it: the version
    # before this one still selects it while this one starts.
    [(what, _, table, column)] = found
    assert (what, table, column.name) == ("remove_column", "tours", "cancellation_policy")
