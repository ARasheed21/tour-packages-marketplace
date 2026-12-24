"""Refunds through the API: cancellations, admins, and what everybody sees."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.modules.audit.models import AuditEvent
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.payments.models import PaymentRefund
from app.modules.payments.ports import GatewayUnavailable
from app.modules.users.models import UserRole
from tests.factories import make_booking, make_tour_date, make_user
from tests.helpers import auth_headers
from tests.integration.test_payments import World, _code
from tests.payments import Payments

S = BookingStatus
HALF = {
    "policy_id": None,
    "name": "Half",
    "description": "Half of the price.",
    "rules": [{"min_hours_before": 0, "penalty_percent": 50}],
}


class Refunds(World):
    admin: dict[str, str]

    async def setup(self) -> None:
        await super().setup()
        self.admin = auth_headers(await make_user(self.session, role=UserRole.admin))
        await self.session.commit()

    async def paid(self, **fields: Any) -> Booking:
        booking = await self.waiting(**fields)
        assert (await self.call(booking)).status_code == 200
        assert await self.tell(self.pay.pay()) == "paid"
        return await self.reload(booking)

    async def cancel(self, booking: Booking, penalty: str = "0.00") -> Any:
        return await self.client.post(
            f"/api/v1/bookings/{booking.id}/cancel",
            headers=self.headers,
            json={"confirmed_penalty": penalty},
        )

    async def rows(self) -> list[PaymentRefund]:
        stmt = select(PaymentRefund).order_by(PaymentRefund.id)
        found = await self.session.execute(stmt.execution_options(populate_existing=True))
        return list(found.scalars())

    async def view(self, booking: Booking) -> Any:
        r = await self.client.get(
            f"/api/v1/admin/bookings/{booking.id}/payment", headers=self.admin
        )
        assert r.status_code == 200, r.text
        return r.json()

    async def give(self, booking: Booking, amount: str, left: str, reason: str = "Sorry") -> Any:
        payment = await self.payment(booking)
        return await self.client.post(
            f"/api/v1/admin/payments/{payment.id}/refunds",
            headers=self.admin,
            json={"amount": amount, "left": left, "reason": reason},
        )

    async def decide(self, refund: PaymentRefund, what: str) -> Any:
        return await self.client.post(
            f"/api/v1/admin/payments/refunds/{refund.id}/{what}", headers=self.admin
        )


@pytest.fixture
async def world(app: FastAPI, client: AsyncClient, db_session: AsyncSession) -> Refunds:
    pay = Payments()
    app.state.payments = pay.context
    w = Refunds(client, db_session, pay)
    await w.setup()
    return w


# --- cancellations -----------------------------------------------------------------------------


async def test_a_free_cancellation_gives_everything_back(
    world: Refunds, drain: Any, outbox: list[tuple[str, str, str]]
) -> None:
    booking = await world.paid()
    r = await world.call(booking, "GET")
    assert r.json()["refund_if_cancelled"] == {"penalty_amount": "0.00", "amount": "5000.00"}
    assert (await world.cancel(booking)).status_code == 200
    [refund] = await world.rows()  # saved with the cancellation, not yet sent
    assert (refund.amount_minor, refund.reason, refund.status) == (500_000, "cancelled", "due")
    assert refund.requested_by == world.traveler.id
    r = await world.call(booking, "GET")
    assert r.json()["refund_if_cancelled"] is None
    assert r.json()["refunds"][0]["state"] == "on_its_way"

    await drain()
    [refund] = await world.rows()
    assert (refund.status, refund.tries) == ("done", 1) and refund.gateway_refund_id
    [order] = world.pay.gateway.orders.values()
    assert order.transactions[0].refunded_minor == 500_000
    [first] = [t for to, s, t in outbox if s == "You cancelled your booking"]
    assert "We return EGP 5,000.00 to the card or wallet you paid with." in first
    [second] = [t for to, s, t in outbox if s == "Your refund was sent"]
    assert "Refund: EGP 5,000.00" in second
    assert not [s for _, s, _ in outbox if s.startswith("Money is on its way")]
    stmt = select(AuditEvent.metadata_).where(AuditEvent.action == "payment.refunded")
    [facts] = (await world.session.execute(stmt)).scalars()
    assert facts == {
        "refund_amount": "5000.00", "refund_currency": "EGP", "refund_reason": "cancelled",
    }  # fmt: skip


async def test_a_penalty_is_kept(world: Refunds, drain: Any) -> None:
    booking = await world.paid(cancellation_terms=HALF)
    r = await world.call(booking, "GET")
    assert r.json()["refund_if_cancelled"] == {"penalty_amount": "50.00", "amount": "2500.00"}
    assert (await world.cancel(booking, "50.00")).status_code == 200
    await drain()
    [refund] = await world.rows()
    assert (refund.amount_minor, refund.status) == (250_000, "done")
    assert (await world.view(booking))["left"] == "2500.00"


async def test_a_full_penalty_returns_nothing(
    world: Refunds, drain: Any, outbox: list[tuple[str, str, str]]
) -> None:
    terms = HALF | {"rules": [{"min_hours_before": 0, "penalty_percent": 100}]}
    booking = await world.paid(cancellation_terms=terms)
    assert (await world.cancel(booking, "100.00")).status_code == 200
    await drain()
    assert await world.rows() == []
    [text] = [t for _, s, t in outbox if s == "You cancelled your booking"]
    assert "The penalty takes all of your payment" in text


async def test_whoever_else_cancels_everything_goes_back(world: Refunds, drain: Any) -> None:
    first = await world.paid(cancellation_terms=HALF)
    r = await world.client.post(
        f"/api/v1/provider/bookings/{first.id}/cancel",
        headers=auth_headers(world.provider),
        json={"reason": "The boat broke down."},
    )
    assert r.status_code == 200, r.text
    second = await world.paid(cancellation_terms=HALF)
    r = await world.client.patch(
        f"/api/v1/admin/bookings/{second.id}",
        headers=world.admin,
        json={"status": "cancelled", "reason": "Storm"},
    )
    assert r.status_code == 200, r.text
    assert [refund.amount_minor for refund in await world.rows()] == [500_000, 500_000]


async def test_nothing_goes_back_when_nothing_was_paid(world: Refunds) -> None:
    booking = await world.waiting()
    await world.call(booking)
    assert (await world.cancel(booking)).status_code == 200
    offline = await make_booking(
        world.session, world.traveler, world.tour, world.date, status=S.accepted
    )
    await world.session.commit()
    assert (await world.cancel(offline)).status_code == 200
    assert await world.rows() == []


async def test_a_refused_cancellation_refunds_nothing(world: Refunds) -> None:
    booking = await world.paid(cancellation_terms=HALF)
    assert _code(await world.cancel(booking)) == (409, "CANCELLATION_PENALTY_CHANGED")
    assert await world.rows() == []


async def test_a_no_show_and_its_correction_refund_nothing(world: Refunds) -> None:
    past = await make_tour_date(world.session, world.tour, days_from_now=-3)
    booking = await world.paid()
    booking.tour_date_id = past.id
    await world.session.commit()
    for status in ("no_show", "completed"):
        r = await world.client.patch(
            f"/api/v1/admin/bookings/{booking.id}", headers=world.admin, json={"status": status}
        )
        assert r.status_code == 200, r.text
    assert await world.rows() == []


async def test_refunds_wait_while_payments_are_off(world: Refunds, drain: Any) -> None:
    booking = await world.paid()
    gateway, mode = world.pay.context.gateway, world.pay.context.mode
    world.pay.context.gateway = world.pay.context.mode = None
    assert (await world.cancel(booking)).status_code == 200
    await drain()
    assert [r.status for r in await world.rows()] == ["due"]
    world.pay.context.gateway, world.pay.context.mode = gateway, mode
    await drain()
    assert [r.status for r in await world.rows()] == ["done"]


# --- admins ------------------------------------------------------------------------------------


async def test_an_admin_gives_more_back(
    world: Refunds, drain: Any, outbox: list[tuple[str, str, str]]
) -> None:
    booking = await world.paid()
    r = await world.give(booking, "1000.00", "5000.00", "They were ill")
    assert r.status_code == 200, r.text
    assert r.json()["left"] == "4000.00"
    [refund] = r.json()["refunds"]
    assert (refund["reason"], refund["note"], refund["status"]) == ("admin", "They were ill", "due")
    # A double click, or another admin who still sees the old page.
    r = await world.give(booking, "1000.00", "5000.00")
    assert _code(r) == (409, "REFUND_LEFT_CHANGED")
    assert r.json()["error"]["details"] == {"left": "4000.00"}
    assert _code(await world.give(booking, "4000.01", "4000.00")) == (422, "REFUND_TOO_LARGE")
    await drain()
    subjects = [s for to, s, _ in outbox if to == "mona@example.com"]
    assert subjects[-2:] == ["Money is on its way back to you", "Your refund was sent"]
    r = await world.call(booking, "GET")
    assert "ill" not in r.text  # the note is for admins
    stmt = select(AuditEvent).where(AuditEvent.action == "payment.refund_requested")
    [event] = (await world.session.execute(stmt)).scalars()
    assert (event.entity_type, event.entity_id) == ("booking", booking.id)
    assert "ill" not in str(event.metadata_)


async def test_what_was_given_before_counts_when_it_is_cancelled(
    world: Refunds, drain: Any
) -> None:
    booking = await world.paid(cancellation_terms=HALF)
    await world.give(booking, "1000.00", "5000.00")
    r = await world.call(booking, "GET")
    assert r.json()["refund_if_cancelled"]["amount"] == "1500.00"
    await world.cancel(booking, "50.00")  # while the first is not sent yet
    await drain()
    assert [(r.amount_minor, r.status) for r in await world.rows()] == [
        (100_000, "done"), (150_000, "done"),
    ]  # fmt: skip
    assert _code(await world.give(booking, "2500.01", "2500.00")) == (422, "REFUND_TOO_LARGE")
    assert (await world.give(booking, "2500.00", "2500.00")).json()["left"] == "0.00"
    assert _code(await world.give(booking, "1.00", "1.00")) == (409, "NOTHING_TO_REFUND")
    await drain()
    [order] = world.pay.gateway.orders.values()
    assert order.transactions[0].refunded_minor == 500_000


async def test_an_unpaid_booking_has_nothing_to_refund(world: Refunds) -> None:
    booking = await world.waiting()
    await world.call(booking)
    assert _code(await world.give(booking, "1.00", "1.00")) == (409, "NOTHING_TO_REFUND")


@pytest.mark.parametrize("amount", ["0", "-1", "1.001", "x"])
async def test_odd_amounts_are_refused(world: Refunds, amount: str) -> None:
    booking = await world.paid()
    assert (await world.give(booking, amount, "5000.00")).status_code == 422


async def _stuck(world: Refunds, booking: Booking) -> PaymentRefund:
    payment = await world.payment(booking)
    await world.session.execute(
        update(PaymentRefund).values(status="needs_attention", problem="refused_400", tries=5)
    )
    payment.needs_attention = "refund_failed"
    await world.session.commit()
    [refund] = await world.rows()
    return refund


async def test_a_stuck_refund_is_tried_again(world: Refunds, drain: Any) -> None:
    booking = await world.paid()
    await world.cancel(booking)
    refund = await _stuck(world, booking)
    await drain()
    assert (await world.rows())[0].status == "needs_attention"  # it is left alone
    r = await world.decide(refund, "retry")
    assert (r.status_code, r.json()["needs_attention"]) == (200, None)
    await drain()
    assert (await world.rows())[0].status == "done"
    for what in ("retry", "finish"):
        assert _code(await world.decide(refund, what)) == (409, "REFUND_NOT_STUCK")


async def test_what_our_team_does_with_a_refund_is_in_the_audit_log(world: Refunds) -> None:
    booking = await world.paid()
    await world.cancel(booking)
    refund = await _stuck(world, booking)
    assert (await world.decide(refund, "retry")).status_code == 200
    refund = await _stuck(world, booking)
    assert (await world.decide(refund, "finish")).status_code == 200
    stmt = select(AuditEvent.action).where(AuditEvent.entity_id == booking.id)
    actions = list((await world.session.execute(stmt.order_by(AuditEvent.id))).scalars())
    assert actions[-2:] == ["payment.refund_retried", "payment.refund_closed"]


async def test_a_refund_made_in_the_dashboard_is_taken_over(world: Refunds) -> None:
    booking = await world.paid()
    await world.cancel(booking)
    refund = await _stuck(world, booking)
    await world.pay.gateway.refund(refund.transaction_id, 300_000)
    r = await world.decide(refund, "finish")
    assert r.status_code == 200, r.text
    [out] = r.json()["refunds"]
    assert (out["amount"], out["status"]) == ("3000.00", "done")
    assert (r.json()["left"], r.json()["needs_attention"]) == ("2000.00", None)


async def test_a_refund_returned_another_way_is_closed(world: Refunds, drain: Any) -> None:
    booking = await world.paid()
    await world.cancel(booking)
    refund = await _stuck(world, booking)
    gateway: Any = world.pay.gateway
    get = gateway.get_transaction

    async def down(_: str) -> Any:
        raise GatewayUnavailable

    gateway.get_transaction = down
    assert _code(await world.decide(refund, "finish")) == (409, "PAYMENT_UNAVAILABLE")
    gateway.get_transaction = get
    r = await world.decide(refund, "finish")
    assert (r.json()["refunds"][0]["status"], r.json()["needs_attention"]) == ("closed", None)
    await drain()
    [order] = gateway.orders.values()
    assert order.transactions[0].refunded_minor == 0
    r = await world.call(booking, "GET")
    assert r.json()["refunds"][0]["state"] == "returned_otherwise"


async def test_the_list_of_payments(world: Refunds, drain: Any) -> None:
    async def listed(**query: Any) -> list[Any]:
        r = await world.client.get("/api/v1/admin/payments", headers=world.admin, params=query)
        assert r.status_code == 200, r.text
        assert r.json()["page"]["total"] == len(r.json()["items"])
        return r.json()["items"]  # type: ignore[no-any-return]

    assert await listed() == []
    unpaid = await world.waiting()
    await world.call(unpaid)
    booking = await world.paid()
    await world.give(booking, "1000.00", "5000.00")
    first, second = await listed()
    assert first["name"] == f"{booking.contact_name}, {world.tour.title}"
    assert (first["reference_id"], first["refunding"]) == (str(booking.id), "1000.00")
    assert second["state"] == "unpaid"
    assert len(await listed(state="paid")) == len(await listed(refund="on_its_way")) == 1
    await drain()
    [row] = await listed(refund="done")
    assert (row["refunded"], row["refunding"]) == ("1000.00", "0.00")
    assert await listed(needs_attention=True) == []
    r = await world.client.get("/api/v1/admin/payments?limit=1", headers=world.admin)
    cursor = r.json()["page"]["next_cursor"]
    r = await world.client.get(f"/api/v1/admin/payments?cursor={cursor}", headers=world.admin)
    assert [i["reference_id"] for i in r.json()["items"]] == [str(unpaid.id)]


async def test_a_start_that_moved_makes_it_free(world: Refunds) -> None:
    booking = await world.paid(cancellation_terms=HALF)
    booking.free_cancellation = True
    await world.session.commit()
    assert utc_now() + timedelta(hours=1) < world.date.starts_at
    assert (await world.cancel(booking)).status_code == 200
    [refund] = await world.rows()
    assert refund.amount_minor * Decimal("0.01") == Decimal(5000)


async def test_what_was_returned_another_way_counts_when_it_is_cancelled(world: Refunds) -> None:
    booking = await world.paid()
    await world.give(booking, "1000.00", "5000.00")
    [refund] = await world.rows()
    refund.status = "needs_attention"
    await world.session.commit()
    r = await world.decide(refund, "finish")
    # An admin can still correct a wrong "closed" ...
    assert (r.json()["refunds"][0]["status"], r.json()["left"]) == ("closed", "5000.00")
    r = await world.call(booking, "GET")
    assert r.json()["refund_if_cancelled"]["amount"] == "4000.00"
    # ... but nothing by itself returns the same money again.
    assert (await world.cancel(booking)).status_code == 200
    assert [row.amount_minor for row in await world.rows()] == [100_000, 400_000]
