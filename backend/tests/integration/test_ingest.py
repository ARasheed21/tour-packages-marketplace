"""Events become notifications, exactly once (spec D§8.5)."""

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.events import (
    BookingAcceptedData,
    BookingSummary,
    Envelope,
    Recipient,
)
from app.contracts.notifications import Channel, NotificationRequest, RecipientContact
from app.core.clock import utc_now
from app.core.outbox import MAX_EVENT_ATTEMPTS, OutboxEvent, OutboxStatus, publish
from app.modules.notifications.models import DeliveryStatus, Notification, NotificationDelivery
from app.modules.notifications.service import IdempotencyConflict, RecipientNotFound
from app.modules.notifications.templates import TemplateError, TemplateRegistry
from tests.conftest import Drain
from tests.factories import make_user

MONA = Recipient(user_id=uuid4(), email="mona@example.com", name="Mona")
OWNER = Recipient(user_id=uuid4(), email="owner@example.com", name="Nile Tours")


def _accepted(title: str = "Nile Cruise") -> BookingAcceptedData:
    return BookingAcceptedData(
        booking=BookingSummary(
            booking_id=uuid4(),
            tour_id=uuid4(),
            tour_title=title,
            tour_date=utc_now().date(),
            travelers=2,
            total_price="300.00",  # type: ignore[arg-type]
        ),
        note=None,
        traveler=MONA,
        provider=OWNER,
    )


async def _publish(session: AsyncSession, *data: BookingAcceptedData) -> list[UUID]:
    ids = []
    for item in data:
        event_id = await publish(session, item, actor_id=OWNER.user_id)
        assert event_id is not None
        ids.append(event_id)
    await session.commit()
    return ids


async def _deliveries(session: AsyncSession) -> list[NotificationDelivery]:
    stmt = select(NotificationDelivery).order_by(NotificationDelivery.channel)
    return list(await session.scalars(stmt.execution_options(populate_existing=True)))


async def test_an_event_becomes_one_notification(
    app: FastAPI, db_session: AsyncSession, drain: Drain, outbox: Any
) -> None:
    app.state.delivery_step.sender.senders.clear()  # keep the email pending for this test
    [event_id] = await _publish(db_session, _accepted())
    await drain()
    [notification] = (await db_session.scalars(select(Notification))).all()
    assert notification.recipient_id == str(MONA.user_id)
    assert notification.type == "booking_accepted"
    assert notification.source_event_id == event_id
    assert notification.in_app and notification.title == "Booking accepted"
    assert notification.link == f"/account/bookings/{notification.data['booking_id']}"
    assert "mona@example.com" not in str(notification.data)
    email, in_app = await _deliveries(db_session)
    assert (in_app.channel, in_app.status) == (Channel.in_app, DeliveryStatus.sent)
    assert (email.channel, email.address) == (Channel.email, "mona@example.com")
    assert email.subject == "Your booking request was accepted"
    assert email.status is DeliveryStatus.pending  # no provider is left to send it

    # Draining again, or the same envelope again, changes nothing.
    await drain()
    event = await db_session.get_one(OutboxEvent, event_id)
    await db_session.execute(
        update(OutboxEvent).where(OutboxEvent.id == event_id).values(status=OutboxStatus.pending)
    )
    await drain()
    assert event is not None
    assert len((await db_session.scalars(select(Notification))).all()) == 1


async def test_a_direct_request_without_an_address_skips_email(
    app: FastAPI, db_session: AsyncSession
) -> None:
    service = app.state.notification_service(db_session)
    request = NotificationRequest(
        recipient_id="someone",
        type="tour_approved",
        data={"tour_id": str(uuid4()), "tour_title": "Alps"},
        recipient=RecipientContact(user_id="someone", email=None, name="Pat"),
        idempotency_key="api:test:1",
    )
    result = await service.ingest(request)
    assert result.created
    assert dict(result.deliveries) == {
        Channel.in_app: DeliveryStatus.sent,
        Channel.email: DeliveryStatus.skipped,
    }
    [email] = [d for d in await _deliveries(db_session) if d.channel is Channel.email]
    assert email.skip_reason == "no_address"


async def test_the_directory_is_asked_when_the_request_has_no_contact(
    app: FastAPI, db_session: AsyncSession
) -> None:
    user = await make_user(db_session, email="sara@example.com")
    service = app.state.notification_service(db_session)
    data = {"tour_id": str(uuid4()), "tour_title": "Alps"}
    result = await service.ingest(
        NotificationRequest(
            recipient_id=str(user.id), type="tour_approved", data=data, idempotency_key="a"
        )
    )
    [email] = [d for d in await _deliveries(db_session) if d.channel is Channel.email]
    assert email.address == "sara@example.com" and result.created
    with pytest.raises(RecipientNotFound):
        await service.ingest(
            NotificationRequest(
                recipient_id=str(uuid4()), type="tour_approved", data=data, idempotency_key="b"
            )
        )


async def test_one_channel_only_and_idempotency_conflicts(
    app: FastAPI, db_session: AsyncSession
) -> None:
    service = app.state.notification_service(db_session)
    contact = RecipientContact(user_id="r", email="r@example.com", name="R")
    request = NotificationRequest(
        recipient_id="r",
        type="tour_approved",
        data={"tour_id": str(uuid4()), "tour_title": "Alps"},
        recipient=contact,
        channel=Channel.in_app,
        idempotency_key="api:admin:k",
        request_hash="one",
    )
    first = await service.ingest(request)
    assert first.deliveries == [(Channel.in_app, DeliveryStatus.sent)]
    again = await service.ingest(request)
    assert (again.notification_id, again.created) == (first.notification_id, False)
    with pytest.raises(IdempotencyConflict):
        await service.ingest(request.model_copy(update={"request_hash": "two"}))


async def test_an_in_app_only_category_never_creates_an_email(
    app: FastAPI, db_session: AsyncSession, tmp_path: Any
) -> None:
    (tmp_path / "news.en.toml").write_text(
        'category = "announcements"\nchannels = ["in_app", "email"]\n'
        '[in_app]\ntitle = "News"\nbody = "{{ text }}"\n'
        '[email]\nsubject = "News"\nbody = "{{ text }}"\n',
        encoding="utf-8",
    )
    service = app.state.notification_service(db_session)
    service.registry = TemplateRegistry.load(tmp_path)
    result = await service.ingest(
        NotificationRequest(
            recipient_id="r",
            type="news",
            data={"text": "Hello"},
            recipient=RecipientContact(user_id="r", email="r@example.com", name="R"),
            idempotency_key="n",
        )
    )
    assert result.deliveries == [(Channel.in_app, DeliveryStatus.sent)]


async def test_a_template_error_dead_letters_only_its_event(
    app: FastAPI,
    db_session: AsyncSession,
    drain: Drain,
    outbox: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = TemplateRegistry.render

    def render(self: TemplateRegistry, type_: str, locale: str, context: Any) -> Any:
        if context.get("tour_title") == "Broken":
            raise TemplateError("booking_accepted.email.body")
        return real(self, type_, locale, context)

    monkeypatch.setattr(TemplateRegistry, "render", render)
    bad, good = await _publish(db_session, _accepted("Broken"), _accepted("Fine"))
    for _ in range(MAX_EVENT_ATTEMPTS):
        await db_session.execute(
            update(OutboxEvent)
            .where(OutboxEvent.id == bad)
            .values(available_at=utc_now() - timedelta(seconds=1))
        )
        await drain()
    dead = await db_session.get_one(OutboxEvent, bad, populate_existing=True)
    assert dead.status is OutboxStatus.dead
    assert dead.last_error == "TemplateError: booking_accepted.email.body"
    ok = await db_session.get_one(OutboxEvent, good, populate_existing=True)
    assert ok.status is OutboxStatus.processed
    assert [subject for _, subject, _ in outbox] == ["Your booking request was accepted"]
    titles = (await db_session.scalars(select(Notification.data["tour_title"].astext))).all()
    assert titles == ["Fine"]  # nothing half-made of the broken one


async def test_the_envelope_is_valid(db_session: AsyncSession) -> None:
    [event_id] = await _publish(db_session, _accepted())
    row = await db_session.get_one(OutboxEvent, event_id)
    assert Envelope.model_validate(row.payload).type == "BookingAccepted"
