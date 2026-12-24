"""Paying for a booking through the API, with the fake gateway."""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.integrations.gateway import PAYMENT_CALLBACK_PATH
from app.modules.audit.models import AuditEvent
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.bookings.repository import BookingRepository
from app.modules.payments.gateways.fake import FixedRate
from app.modules.payments.models import ExchangeRate, Payment, PaymentAttempt, PaymentCallback
from app.modules.payments.ports import GatewayRefused, GatewayUnavailable
from app.modules.payments.service import handle_callback
from app.modules.tours.models import Tour, TourDate, TourStatus
from app.modules.users.models import User, UserRole
from tests.factories import make_booking, make_provider, make_tour, make_tour_date, make_user
from tests.helpers import auth_headers
from tests.payments import Payments

S = BookingStatus


@pytest.fixture
def pay(app: FastAPI) -> Payments:
    payments = Payments()
    app.state.payments = payments.context
    return payments


class World:
    def __init__(self, client: AsyncClient, session: AsyncSession, pay: Payments) -> None:
        self.client, self.session, self.pay = client, session, pay
        self.provider: User
        self.traveler: User
        self.tour: Tour
        self.date: TourDate

    async def setup(self) -> None:
        self.provider = await make_provider(self.session)
        assert self.provider.provider_profile is not None
        self.provider.provider_profile.online_payments = True
        self.traveler = await make_user(self.session, email="mona@example.com")
        self.tour = await make_tour(self.session, self.provider, status=TourStatus.published)
        self.date = await make_tour_date(self.session, self.tour)
        await self.session.commit()
        self.headers = auth_headers(self.traveler)

    async def waiting(self, **fields: Any) -> Booking:
        booking = await make_booking(
            self.session, self.traveler, self.tour, self.date, status=S.awaiting_payment, **fields
        )
        await self.session.commit()
        return booking

    async def call(
        self, booking: Booking, method: str = "POST", path: str = "", **json: Any
    ) -> Any:
        url = f"/api/v1/bookings/{booking.id}/payment{path}"
        body = {"json": json} if json else {}
        return await self.client.request(method, url, headers=self.headers, **body)

    async def tell(self, found: Any, **changes: Any) -> str:
        """The gateway's message arrives."""
        body, query = self.pay.message(found, **changes)
        return await handle_callback(self.session, self.pay.context, body, query)

    async def reload(self, booking: Booking) -> Booking:
        await self.session.refresh(booking)
        return booking

    async def payment(self, booking: Booking) -> Payment:
        stmt = select(Payment).where(Payment.reference_id == booking.id)
        return (await self.session.execute(stmt)).scalar_one()

    async def attempts(self) -> list[str]:
        stmt = select(PaymentAttempt.status).order_by(PaymentAttempt.id)
        return list((await self.session.execute(stmt)).scalars())


@pytest.fixture
async def world(client: AsyncClient, db_session: AsyncSession, pay: Payments) -> World:
    w = World(client, db_session, pay)
    await w.setup()
    return w


def _code(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


# --- the whole way -----------------------------------------------------------------------------


async def test_book_accept_pay_and_it_is_confirmed(
    world: World, drain: Any, outbox: list[tuple[str, str, str]]
) -> None:
    traveler, provider = auth_headers(world.traveler), auth_headers(world.provider)
    body = {
        "tour_id": str(world.tour.id),
        "tour_date_id": str(world.date.id),
        "number_of_travelers": 2,
        "contact_name": "Mona Adel",
        "contact_email": "contact@example.com",
        "contact_phone": "+201000000000",
    }
    r = await world.client.post("/api/v1/bookings", headers=traveler, json=body)
    assert r.status_code == 201, r.text
    booking_id = r.json()["id"]
    assert (r.json()["status"], r.json()["payment_required"]) == ("pending", True)
    booking = await world.session.get_one(Booking, booking_id)
    assert booking.commission_percent == 10
    assert _code(await world.call(booking)) == (409, "PAYMENT_NOT_DUE")

    url = f"/api/v1/provider/bookings/{booking_id}"
    r = await world.client.post(f"{url}/accept", headers=provider, json={})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "awaiting_payment"
    assert r.json()["contact_phone"] is None  # not before it is paid
    due = datetime.fromisoformat(r.json()["payment_due_at"])
    assert timedelta(hours=23, minutes=59) < due - utc_now() <= timedelta(hours=24)
    assert world.tour.booking_count == 0 and world.date.reserved_capacity == 2

    r = await world.call(booking, "GET")
    assert r.status_code == 200, r.text
    before = r.json()
    assert (before["price"], before["price_currency"]) == ("100.00", "USD")
    assert (before["state"], before["mode"], before["amount"]) == ("unpaid", "test", "5000.00")

    link = (await world.call(booking)).json()["url"]
    assert link.startswith("http://site/api/v1/payments/fake/")
    assert (await world.call(booking)).json()["url"] == link  # two tabs, one payment
    [order] = world.pay.gateway.orders.values()
    assert order.request.amount.model_dump() == {"amount_minor": 500_000, "currency": "EGP"}
    assert (
        order.request.return_url == f"http://site/account/bookings/{booking_id}/payment?returned=1"
    )
    assert order.request.callback_url == f"http://site{PAYMENT_CALLBACK_PATH}"
    r = await world.call(booking, "GET")
    assert (r.json()["amount"], r.json()["currency"], r.json()["rate"]) == ("5000.00", "EGP", "50")
    assert r.json()["waiting"] and r.json()["can_pay"]

    assert await world.tell(world.pay.pay()) == "paid"
    await world.reload(booking)
    assert booking.status is S.accepted
    await world.session.refresh(world.tour)
    assert world.tour.booking_count == 1
    r = await world.call(booking, "GET")
    assert (r.json()["state"], r.json()["can_pay"], r.json()["refunds"]) == ("paid", False, [])
    assert _code(await world.call(booking)) == (409, "PAYMENT_NOT_DUE")
    r = await world.client.get(url, headers=provider)
    assert r.json()["contact_phone"] == "+201000000000"

    await drain()
    sent = {(to, subject): text for to, subject, text in outbox}
    pay_now = sent["mona@example.com", "Your booking was accepted: please pay now"]
    assert f"http://localhost:5173/account/bookings/{booking_id}/payment" in pay_now or (
        f"/account/bookings/{booking_id}/payment" in pay_now
    )
    receipt = sent["mona@example.com", "Payment received: your booking is confirmed"]
    assert "Paid: EGP 5,000.00" in receipt and "USD 100.00" in receipt
    assert (world.provider.email, "A booking is paid and confirmed") in sent
    assert not any(subject.lower() == "booking is confirmed" for _, subject in sent)

    stmt = select(AuditEvent).where(AuditEvent.entity_id == booking.id).order_by(AuditEvent.id)
    events = list((await world.session.execute(stmt)).scalars())
    assert [e.action for e in events] == [
        "booking.created",
        "booking.awaiting_payment",
        "booking.accepted",
    ]
    assert (events[-1].actor_id, events[-1].reason) == (None, "payment_received")


@pytest.mark.parametrize("off", ["payments", "provider"])
async def test_without_online_payments_nothing_changes(world: World, off: str) -> None:
    assert world.provider.provider_profile is not None
    if off == "payments":
        world.pay.context.mode = None
    else:
        world.provider.provider_profile.online_payments = False
    await world.session.commit()
    body = {
        "tour_id": str(world.tour.id),
        "tour_date_id": str(world.date.id),
        "number_of_travelers": 1,
        "contact_name": "Mona",
        "contact_email": "m@example.com",
    }
    r = await world.client.post("/api/v1/bookings", headers=auth_headers(world.traveler), json=body)
    assert r.status_code == 201, r.text
    assert (r.json()["payment_required"], r.json()["payment_due_at"]) == (False, None)
    booking = await world.session.get_one(Booking, r.json()["id"])
    assert booking.commission_percent is None
    r = await world.client.post(
        f"/api/v1/provider/bookings/{booking.id}/accept",
        headers=auth_headers(world.provider),
        json={},
    )
    assert r.json()["status"] == "accepted"
    for method in ("GET", "POST"):
        assert _code(await world.call(booking, method)) == (404, "NOT_FOUND")


async def test_the_deadline_is_never_after_the_start(world: World) -> None:
    soon = await make_tour_date(world.session, world.tour, days_from_now=1)
    booking = await make_booking(
        world.session, world.traveler, world.tour, soon,
        payment_required=True, commission_percent=10,
    )  # fmt: skip
    await world.session.commit()
    r = await world.client.post(
        f"/api/v1/provider/bookings/{booking.id}/accept",
        headers=auth_headers(world.provider),
        json={},
    )
    assert datetime.fromisoformat(r.json()["payment_due_at"]) == soon.starts_at


async def test_a_start_that_moves_shortens_the_deadline_but_never_makes_one(world: World) -> None:
    date = await make_tour_date(world.session, world.tour, days_from_now=2)
    waiting = await make_booking(
        world.session, world.traveler, world.tour, date, status=S.awaiting_payment
    )
    pending = await make_booking(world.session, world.traveler, world.tour, date)
    await world.session.commit()
    before = waiting.payment_due_at
    repo = BookingRepository(world.session)
    for hours, expected in ((30, before), (3, None)):
        start = utc_now() + timedelta(hours=hours)
        await repo.start_moved(date.id, start)
        await world.session.refresh(waiting)
        await world.session.refresh(pending)
        assert waiting.payment_due_at == (expected or start)
        assert pending.payment_due_at is None and pending.free_cancellation


async def test_unpaid_bookings_count_as_open_requests(world: World) -> None:
    for _ in range(10):
        await world.waiting(travelers=1)
    other = await make_tour_date(world.session, world.tour, days_from_now=9)
    body = {
        "tour_id": str(world.tour.id),
        "tour_date_id": str(other.id),
        "number_of_travelers": 1,
        "contact_name": "Mona",
        "contact_email": "m@example.com",
    }
    r = await world.client.post("/api/v1/bookings", headers=world.headers, json=body)
    assert _code(r) == (409, "TOO_MANY_OPEN_REQUESTS")


# --- starting ----------------------------------------------------------------------------------


async def test_a_phone_number_is_needed_and_kept(world: World) -> None:
    booking = await world.waiting(contact_phone=None)
    assert (await world.call(booking, "GET")).json()["phone_needed"] is True
    assert _code(await world.call(booking)) == (422, "PHONE_REQUIRED")
    r = await world.call(booking, phone="+201234567890")
    assert r.status_code == 200, r.text
    assert (await world.reload(booking)).contact_phone == "+201234567890"
    await world.call(booking, phone="+209999999999")
    assert (await world.reload(booking)).contact_phone == "+201234567890"


async def test_after_the_deadline_nobody_starts_a_payment(world: World) -> None:
    booking = await world.waiting(payment_due_at=utc_now() - timedelta(minutes=1))
    assert _code(await world.call(booking)) == (409, "PAYMENT_DEADLINE_PASSED")
    assert (await world.call(booking, "GET")).json()["can_pay"] is False


async def test_text_that_cannot_be_called_is_no_phone_number(world: World) -> None:
    booking = await world.waiting(contact_phone="ask at the desk")
    assert (await world.call(booking, "GET")).json()["phone_needed"] is True
    assert _code(await world.call(booking)) == (422, "PHONE_REQUIRED")
    assert _code(await world.call(booking, phone="call me")) == (422, "VALIDATION_ERROR")
    assert (await world.call(booking, phone="+20 123-456 7890")).status_code == 200
    [order] = world.pay.gateway.orders.values()
    assert order.request.payer.phone == "+201234567890"
    assert world.pay.alerts == []


@pytest.mark.parametrize(
    ("status", "kind"), [(401, "payment_refused"), (400, "payment_page_refused")]
)
async def test_what_one_payer_causes_hides_no_other_alert(
    world: World, status: int, kind: str
) -> None:
    async def refuse(_: Any) -> Any:
        raise GatewayRefused(status)

    booking = await world.waiting()
    gateway: Any = world.pay.gateway
    gateway.create_checkout = refuse
    assert _code(await world.call(booking)) == (409, "PAYMENT_UNAVAILABLE")
    assert [alert[0] for alert in world.pay.alerts] == [kind]


async def test_a_gateway_that_does_not_answer_can_be_tried_again(world: World) -> None:
    booking = await world.waiting()
    gateway: Any = world.pay.gateway
    create = gateway.create_checkout

    async def down(_: Any) -> Any:
        raise GatewayUnavailable

    gateway.create_checkout = down
    assert _code(await world.call(booking)) == (409, "PAYMENT_UNAVAILABLE")
    assert world.pay.alerts == []
    gateway.create_checkout = create
    assert (await world.call(booking)).status_code == 200
    assert await world.attempts() == ["closed", "open"]


async def test_a_gateway_that_refuses_us_is_reported(world: World) -> None:
    booking = await world.waiting()

    async def refuse(_: Any) -> Any:
        raise GatewayRefused(401)

    gateway: Any = world.pay.gateway
    gateway.create_checkout = refuse
    assert _code(await world.call(booking)) == (409, "PAYMENT_UNAVAILABLE")
    [(kind, _, text)] = world.pay.alerts
    assert kind == "payment_refused" and "401" in text


async def test_a_page_that_is_being_made_is_waited_for_a_minute(world: World) -> None:
    booking = await world.waiting()
    await world.call(booking)
    await world.session.execute(
        update(PaymentAttempt).values(status="creating", checkout_url=None, gateway_order_id=None)
    )
    await world.session.commit()
    assert _code(await world.call(booking)) == (409, "PAYMENT_STARTING")
    await world.reload(booking)
    await world.session.execute(
        update(PaymentAttempt).values(created_at=utc_now() - timedelta(minutes=2))
    )
    await world.session.commit()
    assert (await world.call(booking)).status_code == 200
    assert await world.attempts() == ["closed", "open"]


async def test_a_fresh_link_first_asks_about_the_old_one(world: World) -> None:
    booking = await world.waiting()
    first = (await world.call(booking)).json()["url"]
    second = (await world.call(booking, fresh=True)).json()["url"]
    assert first != second
    assert await world.attempts() == ["closed", "open"]
    # An old link does the same without being asked to.
    await world.session.execute(
        update(PaymentAttempt).values(created_at=utc_now() - timedelta(minutes=16))
    )
    await world.session.commit()
    third = (await world.call(booking)).json()["url"]
    assert third != second
    world.pay.pay()  # and the message is lost
    assert _code(await world.call(booking, fresh=True)) == (409, "PAYMENT_NOT_DUE")
    assert (await world.reload(booking)).status is S.accepted


async def test_without_an_answer_the_old_link_stays(world: World) -> None:
    booking = await world.waiting()
    link = (await world.call(booking)).json()["url"]

    async def down(_: str) -> Any:
        raise GatewayUnavailable

    gateway: Any = world.pay.gateway
    gateway.find_by_order = down
    assert (await world.call(booking, fresh=True)).json()["url"] == link
    assert await world.attempts() == ["open"]


async def test_the_amount_stays_when_the_rate_moves(world: World) -> None:
    booking = await world.waiting()
    await world.call(booking)
    await world.session.execute(update(ExchangeRate).values(rate=Decimal(55)))
    await world.session.commit()
    await world.call(booking, fresh=True)
    amounts = {o.request.amount.amount_minor for o in world.pay.gateway.orders.values()}
    assert amounts == {500_000}


async def test_a_payment_of_another_mode_is_never_continued(world: World) -> None:
    booking = await world.waiting()
    await world.call(booking)
    await world.session.execute(update(Payment).values(mode="live"))
    await world.session.commit()
    assert _code(await world.call(booking)) == (409, "PAYMENT_UNAVAILABLE")


async def test_the_payment_page_finds_the_first_rate_itself(world: World) -> None:
    """Right after payments are switched on, the daily job may not have run yet. A page that
    waited for it would have no button to pay with."""
    booking = await world.waiting()
    r = await world.call(booking, "GET")
    assert (r.json()["amount"], r.json()["can_pay"]) == ("5000.00", True)


async def test_no_rate_means_no_payment(world: World) -> None:
    class Broken:
        async def fetch(self, base: str, quote: str) -> Any:
            raise ValueError("down")

    world.pay.context.rates = Broken()
    booking = await world.waiting()
    assert _code(await world.call(booking)) == (409, "PAYMENT_UNAVAILABLE")
    r = await world.call(booking, "GET")
    assert (r.json()["amount"], r.json()["can_pay"]) == (None, False)
    assert world.pay.alerts[0][0] == "exchange_rate_old"


# --- results -----------------------------------------------------------------------------------


async def test_a_message_counts_once(world: World) -> None:
    booking = await world.waiting()
    await world.call(booking)
    found = world.pay.pay()
    assert [await world.tell(found) for _ in range(3)] == ["paid", "duplicate", "duplicate"]
    # The same payment, signed again with another field changed, is known too.
    assert await world.tell(found, live=False) == "known"
    count = select(func.count()).select_from(PaymentCallback)
    assert (await world.session.execute(count)).scalar_one() == 2
    assert world.pay.alerts == []


async def test_a_declined_card_can_be_tried_again(world: World) -> None:
    booking = await world.waiting()
    await world.call(booking)
    assert await world.tell(world.pay.pay(success=False)) == "declined"
    r = await world.call(booking, "GET")
    assert (r.json()["declined"], r.json()["can_pay"], r.json()["waiting"]) == (True, True, False)
    assert (await world.reload(booking)).status is S.awaiting_payment
    await world.call(booking)
    assert await world.tell(world.pay.pay()) == "paid"
    assert await world.attempts() == ["failed", "paid"]


async def test_a_decline_after_the_payment_changes_nothing(world: World) -> None:
    booking = await world.waiting()
    await world.call(booking)
    paid = world.pay.pay()
    await world.tell(paid)
    assert await world.tell(paid, success=False) == "ignored"
    assert await world.tell(paid, id="other", success=False) == "ignored"
    assert (await world.payment(booking)).state == "paid"
    assert (await world.reload(booking)).status is S.accepted


@pytest.mark.parametrize(
    "change",
    [
        {"amount_minor": 1},
        {"currency": "USD"},
        {"integration_id": "2"},
        {"live": True},
    ],
)
async def test_a_payment_that_does_not_fit_is_not_applied(
    world: World, change: dict[str, Any]
) -> None:
    booking = await world.waiting()
    await world.call(booking)
    assert await world.tell(world.pay.pay(), **change) == "mismatch"
    assert (await world.reload(booking)).status is S.awaiting_payment
    assert (await world.payment(booking)).state == "unpaid"
    [(kind, _, _)] = world.pay.alerts
    assert kind.startswith("payment_mismatch_")


async def test_messages_that_mean_nothing_yet(world: World) -> None:
    booking = await world.waiting()
    await world.call(booking)
    found = world.pay.pay()
    assert await world.tell(found, order_id="nobody's") == "unknown_order"
    assert await world.tell(found, pending=True, success=False) == "pending"
    assert await world.tell(found, child=True) == "ignored"
    assert (await world.reload(booking)).status is S.awaiting_payment


async def test_a_second_payment_goes_back(world: World, drain: Any) -> None:
    booking = await world.waiting()
    await world.call(booking)
    first = world.pay.last_order
    await world.call(booking, fresh=True)
    assert await world.tell(world.pay.pay()) == "paid"
    second = world.pay.pay(first)
    assert await world.tell(second) == "paid_twice"
    assert (await world.reload(booking)).status is S.accepted
    # The same order paid by yet another transaction is the same problem, but told about once.
    third = world.pay.pay(first)
    assert await world.tell(third) == "paid_twice"
    assert await world.tell(third, live=False) == "known"
    await drain()
    for extra in (second, third):
        assert (await world.pay.gateway.get_transaction(extra.id)).refunded_minor == 500_000
    r = await world.call(booking, "GET")
    assert [(x["amount"], x["reason"], x["state"]) for x in r.json()["refunds"]] == [
        ("5000.00", "paid_twice", "returned")
    ] * 2
    # The payment itself is untouched: cancelling still gives all of it back.
    assert r.json()["refund_if_cancelled"] == {"penalty_amount": "0.00", "amount": "5000.00"}
    assert await world.tell(third, reversed=True, currency="EGP") in ("ignored", "known")
    assert world.pay.alerts == [] and (await world.payment(booking)).needs_attention is None


async def test_paid_after_a_cancellation_goes_back(
    world: World, drain: Any, outbox: list[tuple[str, str, str]]
) -> None:
    booking = await world.waiting()
    await world.call(booking)
    r = await world.client.post(
        f"/api/v1/bookings/{booking.id}/cancel", headers=auth_headers(world.traveler), json={}
    )
    assert (r.json()["status"], r.json()["penalty_amount"]) == ("cancelled", "0.00")
    assert await world.tell(world.pay.pay()) == "paid_late"
    assert (await world.reload(booking)).status is S.cancelled
    r = await world.call(booking, "GET")
    [refund] = r.json()["refunds"]
    assert (refund["amount"], refund["reason"], refund["state"]) == (
        "5000.00", "paid_late", "on_its_way",
    )  # fmt: skip
    await drain()
    r = await world.call(booking, "GET")
    assert r.json()["refunds"][0]["state"] == "returned"
    subjects = [s for to, s, _ in outbox if to == "mona@example.com"]
    assert subjects[-2:] == ["Money is on its way back to you", "Your refund was sent"]


async def test_the_returning_traveler_asks_for_the_result(world: World) -> None:
    booking = await world.waiting()
    await world.call(booking)
    r = await world.call(booking, path="/check")
    assert (r.json()["state"], r.json()["waiting"]) == ("unpaid", True)
    world.pay.pay()  # the message is lost
    r = await world.call(booking, path="/check")
    assert (r.json()["state"], r.json()["booking_status"]) == ("paid", "accepted")


async def test_the_cancellation_email_of_a_paid_booking_speaks_of_the_money(
    world: World, drain: Any, outbox: list[tuple[str, str, str]]
) -> None:
    booking = await world.waiting()
    await world.call(booking)
    await world.tell(world.pay.pay())
    r = await world.client.post(
        f"/api/v1/provider/bookings/{booking.id}/cancel",
        headers=auth_headers(world.provider),
        json={"reason": "The boat broke down."},
    )
    assert r.status_code == 200, r.text
    await drain()
    [text] = [t for to, subject, t in outbox if subject == "Your booking was cancelled"]
    assert "We return EGP 5,000.00 to the card or wallet you paid with." in text


# --- the callback route ------------------------------------------------------------------------


async def test_the_callback_route_needs_paymob(world: World) -> None:
    r = await world.client.post(PAYMENT_CALLBACK_PATH, content=b"{}")
    assert _code(r) == (404, "NOT_FOUND")  # the fake one has its own way in
    world.pay.gateway.name = "paymob"
    booking = await world.waiting()
    await world.call(booking)
    body, query = world.pay.message(world.pay.pay())
    r = await world.client.post(PAYMENT_CALLBACK_PATH, content=body, params={"hmac": "wrong"})
    assert _code(r) == (401, "INVALID_SIGNATURE")
    r = await world.client.post(
        PAYMENT_CALLBACK_PATH, content=body, params=query, headers={"Content-Type": "text/plain"}
    )
    assert (r.status_code, r.json()) == (200, {"status": "ok"})
    assert (await world.reload(booking)).status is S.accepted


async def test_a_callback_can_be_big_but_not_huge(world: World) -> None:
    for size, status in ((60_000, 404), (70_000, 413)):
        r = await world.client.post(PAYMENT_CALLBACK_PATH, content=b"x" * size)
        assert r.status_code == status


async def test_callbacks_are_not_limited_per_address(world: World) -> None:
    for _ in range(150):
        assert (await world.client.post(PAYMENT_CALLBACK_PATH)).status_code == 404


# --- admins ------------------------------------------------------------------------------------


async def test_an_admin_switches_a_provider_on(world: World) -> None:
    admin = await make_user(world.session, role=UserRole.admin)
    profile = world.provider.provider_profile
    assert profile is not None
    url = f"/api/v1/admin/providers/{profile.id}"
    for enabled in (False, False, True):
        r = await world.client.put(
            f"{url}/online-payments", headers=auth_headers(admin), json={"enabled": enabled}
        )
        assert (r.status_code, r.json()["online_payments"]) == (200, enabled)
    r = await world.client.get(url, headers=auth_headers(admin))
    assert r.json()["online_payments"] is True
    stmt = select(AuditEvent.changes).where(AuditEvent.action == "provider.online_payments_changed")
    changes = list((await world.session.execute(stmt)).scalars())
    assert changes == [{"online_payments": [True, False]}, {"online_payments": [False, True]}]


async def test_an_admin_sees_the_payment_but_no_link(world: World) -> None:
    admin = auth_headers(await make_user(world.session, role=UserRole.admin))
    booking = await world.waiting()
    url = f"/api/v1/admin/bookings/{booking.id}/payment"
    assert _code(await world.client.get(url, headers=admin)) == (404, "NOT_FOUND")
    link = (await world.call(booking)).json()["url"]
    r = await world.client.get(url, headers=admin)
    assert (r.json()["state"], r.json()["amount"]) == ("unpaid", "5000.00")
    [attempt] = r.json()["attempts"]
    assert attempt["gateway_order_id"] == world.pay.last_order and link not in r.text


async def test_a_rate_that_jumps_waits_for_an_admin(world: World) -> None:
    admin = auth_headers(await make_user(world.session, role=UserRole.admin))
    today = utc_now().date()
    world.session.add(
        ExchangeRate(
            base="USD", quote="EGP", day=today - timedelta(days=5), rate=Decimal(30),
            status="active",
        )
    )  # fmt: skip
    booking = await world.waiting()
    world.pay.context.rates = FixedRate("50")
    assert _code(await world.call(booking)) == (409, "PAYMENT_UNAVAILABLE")
    assert [kind for kind, _, _ in world.pay.alerts] == ["exchange_rate", "exchange_rate_old"]
    r = await world.client.get("/api/v1/admin/exchange-rates", headers=admin)
    assert (r.json()["usable"], r.json()["current"]["rate"]) == (False, "30.00000000")
    held = r.json()["held"]
    assert held["rate"] == "50.00000000"
    r = await world.client.post(f"/api/v1/admin/exchange-rates/{held['id']}/confirm", headers=admin)
    assert (r.json()["usable"], r.json()["held"]) == (True, None)
    assert (await world.call(booking)).status_code == 200


# --- suspensions -------------------------------------------------------------------------------


async def test_a_suspended_provider_loses_unpaid_bookings_but_not_paid_ones(world: World) -> None:
    unpaid, paid = await world.waiting(), await world.waiting()
    await world.call(paid)
    await world.tell(world.pay.pay())
    admin = await make_user(world.session, role=UserRole.admin)
    assert world.provider.provider_profile is not None
    r = await world.client.post(
        f"/api/v1/admin/providers/{world.provider.provider_profile.id}/suspend",
        headers=auth_headers(admin),
        json={"reason": "Fake licence"},
    )
    assert r.status_code == 200, r.text
    await world.reload(unpaid)
    assert (unpaid.status, unpaid.cancelled_by) == (S.cancelled, "admin")
    assert unpaid.cancellation_reason and "no longer available" in unpaid.cancellation_reason
    assert (unpaid.penalty_percent, unpaid.penalty_amount) == (0, Decimal("0.00"))
    stmt = select(AuditEvent).where(AuditEvent.action == "booking.cancelled")
    entry = (await world.session.execute(stmt)).scalar_one()
    assert (entry.reason, entry.metadata_) == (
        "provider_suspended",
        {"cancelled_by": "admin", "penalty_percent": 0, "penalty_amount": "0.00"},
    )
    assert (await world.reload(paid)).status is S.accepted
    await world.session.refresh(world.date)
    assert world.date.reserved_capacity == 2
