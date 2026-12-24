"""Payouts: what is ready, one receipt for each transfer, corrections, and the provider's answer."""

import dataclasses
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.payments import PaymentMode
from app.core.clock import utc_now
from app.modules.audit.models import AuditEvent
from app.modules.bookings.models import Booking
from app.modules.notifications.models import Notification
from app.modules.payments.ledger import check_ledger
from app.modules.payments.models import LedgerTransfer, Payment, PaymentEarning, Payout
from app.modules.payments.payouts import remind
from app.modules.payments.vault import Vault
from app.modules.users.models import ApprovalStatus, User, UserRole
from tests.factories import make_media, make_provider, make_user
from tests.helpers import auth_headers, image_bytes
from tests.integration.test_earnings import (  # noqa: F401
    SAVE,
    Earnings,
    _it_adds_up,
    in_test,
)
from tests.integration.test_payments import _code
from tests.integration.test_refunds import HALF
from tests.payments import Payments

SHARE = "4500.00"  # of one booking: EGP 5,000 minus 10%


class PayoutWorld(Earnings):
    async def setup(self) -> None:
        await super().setup()
        assert self.provider.provider_profile is not None
        self.provider_id = str(self.provider.provider_profile.id)
        await self.wait(0)

    async def ended(self, how: str = "complete", **fields: Any) -> Booking:
        booking = await self.happened(**fields)
        await self.end(booking, how)
        return booking

    async def team(self, method: str, path: str = "", **json: Any) -> Any:
        body = {"json": json} if method == "POST" else {"params": json}
        return await self.client.request(
            method, f"/api/v1/admin/payouts{path}", headers=self.admin, **body
        )

    async def ready(self) -> list[Any]:
        r = await self.team("GET", "/ready")
        assert r.status_code == 200, r.text
        return r.json()["items"]  # type: ignore[no-any-return]

    async def lines(self) -> list[Any]:
        r = await self.team("GET", f"/ready/{self.provider_id}")
        assert r.status_code == 200, r.text
        return r.json()["items"]  # type: ignore[no-any-return]

    async def prepare(self, **chosen: Any) -> Any:
        return await self.team("POST", provider_id=self.provider_id, **chosen)

    async def draft(self, **chosen: Any) -> Any:
        r = await self.prepare(**chosen)
        assert r.status_code == 201, r.text
        return r.json()

    async def issue(self, payout: Any, **changes: Any) -> Any:
        body = {"transfer_date": f"{utc_now():%Y-%m-%d}", "bank_reference": "TT-77"} | changes
        return await self.team("POST", f"/{payout['id']}/issue", **body)

    async def sent(self, **chosen: Any) -> Any:
        r = await self.issue(await self.draft(**chosen))
        assert r.status_code == 200, r.text
        return r.json()

    async def cancelled(self, payout: Any, **body: Any) -> Any:
        r = await self.team("POST", f"/{payout['id']}/cancel", **body)
        assert r.status_code == 200, r.text
        return r.json()

    async def mine(self, method: str = "GET", path: str = "", **json: Any) -> Any:
        body = {"json": json} if json else {}
        return await self.client.request(
            method, f"/api/v1/provider/payouts{path}", headers=self.business, **body
        )

    async def refunded(self, booking: Booking, amount: str, left: str, drain: Any) -> None:
        assert (await self.give(booking, amount, left)).status_code == 200
        await drain()


@pytest.fixture
async def world(app: FastAPI, client: AsyncClient, db_session: AsyncSession) -> PayoutWorld:
    pay = Payments(vault=Vault(["a-key-only-for-tests-with-enough-characters"]))
    app.state.payments = pay.context
    w = PayoutWorld(client, db_session, pay)
    await w.setup()
    return w


# --- from ready to the receipt ---


async def test_two_bookings_one_payout_one_receipt(
    world: PayoutWorld, drain: Any, outbox: list[tuple[str, str, str]]
) -> None:
    assert await world.ready() == []
    first, second = await world.ended(), await world.ended("no-show")
    [payee] = await world.ready()
    assert (payee["provider_id"], payee["total"], payee["bookings"]) == (
        world.provider_id, "9000.00", 2,
    )  # fmt: skip
    lines = await world.lines()
    assert [line["booking_id"] for line in lines] == [str(first.id), str(second.id)]
    assert [line["outcome"] for line in lines] == ["completed", "no_show"]

    draft = await world.draft()
    assert (draft["status"], draft["number"], draft["total"]) == ("draft", None, "9000.00")
    assert draft["change"] is None and draft["stale"] is False
    # Reserved for our team. For the provider nothing has happened yet.
    assert await world.ready() == [] and await world.lines() == []
    assert _code(await world.prepare()) == (409, "PAYOUT_NOTHING_READY")
    assert await world.numbers() == {"ready": "9000.00"}
    assert (await world.mine()).json()["items"] == []
    assert _code(await world.mine(path=f"/{draft['id']}")) == (404, "NOT_FOUND")

    r = await world.issue(draft)
    receipt = r.json()
    assert receipt["number"] == f"TEST-PO-{utc_now().year}-0001"
    assert (receipt["status"], receipt["bank_reference"]) == ("issued", "TT-77")
    assert (receipt["payer_name"], receipt["account_last4"]) == ("Tour Packages", None)
    assert await world.numbers() == {"paid_out": "9000.00"}
    assert await world.accounts() == {
        "gateway": -1_000_000, "commission": 100_000, "paid_out": 900_000,
    }  # fmt: skip
    assert [(row["state"], row["left"]) for row in await world.listed()] == [
        ("paid_out", "0.00")
    ] * 2
    assert len(await world.listed(state="paid_out")) == 2

    own = (await world.mine(path=f"/{draft['id']}")).json()
    assert own == {name: receipt[name] for name in own}  # both sides see the same
    assert first.contact_name not in str(own) and first.contact_email not in str(own)
    [row] = (await world.mine()).json()["items"]
    assert (row["number"], row["bookings"]) == (receipt["number"], 2)

    await drain()
    [(to, subject, body)] = [m for m in outbox if "payout" in m[1]]
    assert to == world.provider.email and subject == f"Test payout {receipt['number']}"
    assert "EGP 9,000.00" in body and "no real money" in body
    assert f"/provider/payouts/{draft['id']}" in body

    r = await world.mine("POST", f"/{draft['id']}/confirm")
    assert r.json()["status"] == "confirmed"
    assert (await world.mine("POST", f"/{draft['id']}/confirm")).json() == r.json()
    again = await world.team("POST", f"/{draft['id']}/cancel", reason="Oops")
    assert _code(again) == (409, "INVALID_STATE_TRANSITION")

    stmt = select(AuditEvent).where(AuditEvent.entity_type == "payout").order_by(AuditEvent.id)
    events = list((await world.session.execute(stmt)).scalars())
    assert [e.action for e in events] == ["payout.prepared", "payout.issued", "payout.confirmed"]
    assert events[1].metadata_ == {
        "payout_number": receipt["number"], "payout_total": "9000.00", "payout_currency": "EGP",
    }  # fmt: skip
    assert "TT-77" not in str([e.metadata_ for e in events])


async def test_a_part_now_and_the_rest_later(world: PayoutWorld) -> None:
    await world.ended()
    await world.ended()
    lines = await world.lines()
    one = await world.sent(earning_ids=[lines[1]["earning_id"]])
    assert [line["booking_id"] for line in one["lines"]] == [lines[1]["booking_id"]]
    assert await world.numbers() == {"ready": SHARE, "paid_out": SHARE}
    # Already paid, and not ready.
    r = await world.prepare(earning_ids=[lines[0]["earning_id"], lines[1]["earning_id"]])
    assert _code(r) == (409, "PAYOUT_CHANGED")
    two = await world.sent()
    assert [p["number"][-4:] for p in (one, two)] == ["0001", "0002"]


async def test_what_waits_or_is_held_is_not_ready(world: PayoutWorld) -> None:
    reported = await world.ended("no-show")
    await world.wait(14)
    await world.ended()
    r = await world.client.post(
        f"/api/v1/bookings/{reported.id}/report-problem",
        headers=world.headers,
        json={"note": "I was there."},
    )
    assert r.status_code == 200, r.text
    assert await world.ready() == []
    assert _code(await world.prepare()) == (409, "PAYOUT_NOTHING_READY")
    await world.as_admin(reported, hold=False)
    assert [p["total"] for p in await world.ready()] == [SHARE]


async def test_a_suspended_provider_gets_nothing(world: PayoutWorld) -> None:
    await world.ended()
    sent = await world.sent()
    await world.ended()
    assert world.provider.provider_profile is not None
    world.provider.provider_profile.approval_status = ApprovalStatus.suspended
    await world.session.commit()
    assert await world.ready() == []
    assert _code(await world.prepare()) == (409, "PAYOUT_NOTHING_READY")
    assert await world.numbers() == {"on_hold": SHARE, "paid_out": SHARE}
    # They can still say that the earlier one arrived.
    assert (await world.mine("POST", f"/{sent['id']}/confirm")).status_code == 200


async def test_test_money_never_shows_as_real_money(world: PayoutWorld) -> None:
    await world.ended()
    await world.sent()
    await world.ended()
    assert await world.numbers() == {"ready": SHARE, "paid_out": SHARE}
    world.pay.context.mode = PaymentMode.live
    assert await world.numbers() == {}
    assert await world.ready() == [] and await world.listed() == []
    world.pay.context.mode = PaymentMode.test


async def test_a_balance_has_only_their_own_money(world: PayoutWorld) -> None:
    await world.happened()
    await world.ended()
    await world.sent()
    assert await world.numbers() == {"upcoming": SHARE, "paid_out": SHARE}
    other = await make_provider(world.session)
    await world.session.commit()
    r = await world.client.get("/api/v1/provider/balance", headers=auth_headers(other))
    names = ("upcoming", "waiting", "on_hold", "ready", "paid_out")
    assert {r.json()[name] for name in names} == {"0.00"}


async def test_a_no_show_does_not_end_the_travelers_report(world: PayoutWorld) -> None:
    """Otherwise a provider could free the money of a booking that our team still looks at."""
    booking = await world.happened()
    r = await world.client.post(
        f"/api/v1/bookings/{booking.id}/report-problem",
        headers=world.headers,
        json={"note": "The guide never came."},
    )
    assert r.status_code == 200, r.text
    await world.end(booking, "no-show")
    assert await world.numbers() == {"on_hold": SHARE}
    assert await world.ready() == []


async def test_the_receipt_and_its_email_say_who_and_how_many(
    world: PayoutWorld, drain: Any, outbox: list[tuple[str, str, str]]
) -> None:
    await world.ended()
    await world.ended()
    sent = await world.sent()
    assert world.provider.provider_profile is not None
    assert sent["provider_name"] == world.provider.provider_profile.business_name
    await drain()
    [body] = [b for _, s, b in outbox if s == f"Test payout {sent['number']}"]
    assert "Bookings: 2" in body


# --- cancelling ---


async def test_a_cancelled_receipt_stays_and_its_bookings_are_ready_again(
    world: PayoutWorld, drain: Any, outbox: list[tuple[str, str, str]]
) -> None:
    await world.ended()
    sent = await world.sent()
    r = await world.team("POST", f"/{sent['id']}/cancel")
    assert _code(r) == (422, "PAYOUT_REASON_REQUIRED")
    gone = await world.cancelled(sent, reason="The bank sent it back.")
    assert (gone["status"], gone["number"]) == ("cancelled", sent["number"])
    assert gone["lines"] == sent["lines"]
    assert await world.numbers() == {"ready": SHARE}
    assert (await world.accounts())["payee"] == 450_000
    own = (await world.mine(path=f"/{sent['id']}")).json()
    assert (own["status"], own["cancel_reason"]) == ("cancelled", "The bank sent it back.")
    assert _code(await world.mine("POST", f"/{sent['id']}/confirm"))[0] == 409
    await drain()
    [body] = [b for _, s, b in outbox if s == f"Receipt {sent['number']} was cancelled"]
    assert "Reason: The bank sent it back." in body

    again = await world.sent()
    assert again["number"][-4:] == "0002"
    assert again["lines"][0]["correction"] is False
    assert await world.numbers() == {"paid_out": SHARE}


async def test_a_cancelled_draft_was_never_there(
    world: PayoutWorld, drain: Any, outbox: Any
) -> None:
    await world.ended()
    draft = await world.draft()
    await world.cancelled(draft)
    assert [p["total"] for p in await world.ready()] == [SHARE]
    assert _code(await world.issue(draft)) == (409, "INVALID_STATE_TRANSITION")
    assert _code(await world.mine(path=f"/{draft['id']}")) == (404, "NOT_FOUND")
    assert (await world.sent())["number"][-4:] == "0001"  # no number was lost
    await drain()
    assert not [s for _, s, _ in outbox if "cancelled" in s]


# --- something changes ---


async def test_a_refund_after_a_payout_makes_the_next_one_smaller(
    world: PayoutWorld, drain: Any
) -> None:
    first = await world.ended()
    await world.sent()
    await world.refunded(first, "1000.00", "5000.00", drain)
    assert await world.numbers() == {"ready": "-900.00", "paid_out": SHARE}
    [row] = await world.listed()
    assert (row["state"], row["share"], row["left"]) == ("ready", "3600.00", "-900.00")
    [payee] = await world.ready()
    assert (payee["total"], payee["bookings"]) == ("-900.00", 1)
    assert _code(await world.prepare()) == (409, "PAYOUT_NOTHING_READY")

    second = await world.ended()
    [correction, line] = await world.lines()
    assert (correction["booking_id"], correction["correction"], correction["share"]) == (
        str(first.id), True, "-900.00",
    )  # fmt: skip
    assert (correction["kept"], correction["commission"]) == ("-1000.00", "-100.00")
    # It is part of the payout, also when only the other one is chosen.
    sent = await world.sent(earning_ids=[line["earning_id"]])
    assert sent["total"] == "3600.00"
    assert [entry["booking_id"] for entry in sent["lines"]] == [str(second.id), str(first.id)]
    assert await world.numbers() == {"paid_out": "8100.00"}
    assert await world.accounts() == {
        "gateway": -900_000, "commission": 90_000, "paid_out": 810_000,
    }  # fmt: skip
    assert {row["state"] for row in await world.listed()} == {"paid_out"}


async def test_the_first_payout_is_cancelled_after_its_correction(
    world: PayoutWorld, drain: Any
) -> None:
    first = await world.ended()
    one = await world.sent()
    await world.refunded(first, "1000.00", "5000.00", drain)
    await world.ended()
    two = await world.sent()
    assert two["total"] == "3600.00"
    # The bank returned the first transfer. 3,600 arrived of the 8,100 they earned.
    await world.cancelled(one, reason="Returned")
    assert await world.numbers() == {"ready": SHARE, "paid_out": "3600.00"}
    assert (await world.sent())["total"] == SHARE
    assert await world.numbers() == {"paid_out": "8100.00"}


async def test_a_refund_between_the_draft_and_the_receipt(world: PayoutWorld, drain: Any) -> None:
    booking = await world.ended()
    await world.ended()
    draft = await world.draft()
    await world.refunded(booking, "1000.00", "5000.00", drain)
    seen = (await world.team("GET", f"/{draft['id']}")).json()
    assert seen["total"] == "9000.00"
    assert seen["change"] == {"total_now": "8100.00", "bookings": 1, "account": False}
    r = await world.issue(draft)
    assert _code(r) == (409, "PAYOUT_CHANGED")
    assert r.json()["error"]["details"] == {"total": "9000.00", "total_now": "8100.00"}

    fresh = await world.team("POST", f"/{draft['id']}/refresh")
    assert (fresh.json()["total"], fresh.json()["change"]) == ("8100.00", None)
    assert (await world.issue(draft)).json()["total"] == "8100.00"
    assert await world.numbers() == {"paid_out": "8100.00"}


async def test_the_money_was_sent_before_the_change(world: PayoutWorld, drain: Any) -> None:
    booking = await world.ended()
    draft = await world.draft()
    await world.refunded(booking, "1000.00", "5000.00", drain)
    r = await world.issue(draft, already_sent=True)
    assert (r.status_code, r.json()["total"]) == (200, SHARE)  # what was sent is what it says
    assert await world.numbers() == {"ready": "-900.00", "paid_out": SHARE}


async def test_a_report_takes_a_booking_out_of_the_draft(world: PayoutWorld) -> None:
    booking = await world.ended("no-show")
    await world.ended()
    draft = await world.draft()
    r = await world.client.post(
        f"/api/v1/bookings/{booking.id}/report-problem",
        headers=world.headers,
        json={"note": "I was there."},
    )
    assert r.status_code == 200
    assert _code(await world.issue(draft)) == (409, "PAYOUT_CHANGED")
    fresh = (await world.team("POST", f"/{draft['id']}/refresh")).json()
    assert [line["outcome"] for line in fresh["lines"]] == ["completed"]


async def test_only_a_draft_can_be_refreshed(world: PayoutWorld) -> None:
    await world.ended()
    sent = await world.sent()
    r = await world.team("POST", f"/{sent['id']}/refresh")
    assert _code(r) == (409, "INVALID_STATE_TRANSITION")
    assert (await world.team("GET", f"/{sent['id']}")).json()["lines"] == sent["lines"]


async def test_what_they_owe_us_counts_while_the_booking_is_held(
    world: PayoutWorld, drain: Any
) -> None:
    booking = await world.ended()
    await world.sent()
    await world.refunded(booking, "1000.00", "5000.00", drain)
    r = await world.client.post(
        f"/api/v1/bookings/{booking.id}/report-problem",
        headers=world.headers,
        json={"note": "And the hotel was closed."},
    )
    assert r.status_code == 200, r.text
    assert await world.numbers() == {"ready": "-900.00", "paid_out": SHARE}


async def test_a_wrong_total_is_noticed(world: PayoutWorld, in_test: Any) -> None:  # noqa: F811
    await world.ended()
    await world.sent()
    change = text("UPDATE payouts SET total_minor = total_minor + :by")
    await world.session.execute(change, {"by": 5})
    await world.session.commit()
    await check_ledger(in_test, world.pay.context)
    assert [kind for kind, _, _ in world.pay.alerts] == ["payout_total_wrong"]
    await world.session.execute(change, {"by": -5})
    await world.session.commit()


async def test_every_step_is_in_the_audit_log(world: PayoutWorld) -> None:
    await world.ended()
    draft = await world.draft()
    assert (await world.team("POST", f"/{draft['id']}/refresh")).status_code == 200
    assert (await world.issue(draft)).status_code == 200
    r = await world.mine("POST", f"/{draft['id']}/report-problem", note="Nothing came.")
    assert r.status_code == 200, r.text
    r = await world.team("POST", f"/{draft['id']}/solve", note="It is on its way.")
    assert r.status_code == 200, r.text
    await world.cancelled(draft, reason="Returned")
    stmt = select(AuditEvent.action).where(AuditEvent.entity_type == "payout")
    actions = (await world.session.execute(stmt.order_by(AuditEvent.id))).scalars()
    assert list(actions) == [
        f"payout.{step}"
        for step in (
            "prepared", "refreshed", "issued", "problem_reported", "problem_solved", "cancelled",
        )
    ]  # fmt: skip


async def test_everything_was_refunded_since(world: PayoutWorld, drain: Any) -> None:
    booking = await world.ended()
    draft = await world.draft()
    await world.refunded(booking, "5000.00", "5000.00", drain)
    r = await world.team("POST", f"/{draft['id']}/refresh")
    assert _code(r) == (409, "PAYOUT_NOTHING_READY")
    await world.session.rollback()  # as at the end of every request; here they share a session
    assert (await world.team("GET", f"/{draft['id']}")).json()["change"]["total_now"] == "0.00"


async def test_a_late_cancellation_is_paid_too(world: PayoutWorld) -> None:
    booking = await world.paid(cancellation_terms=HALF)
    await world.cancel(booking, "50.00")
    [line] = (await world.sent())["lines"]
    assert (line["outcome"], line["kept"], line["share"]) == ("cancelled", "2500.00", "2250.00")


# --- the bank account ---


async def test_real_money_needs_an_account_that_has_settled_in(world: PayoutWorld) -> None:
    await world.ended()
    for model in (Payment, PaymentEarning, LedgerTransfer):
        await world.session.execute(text("SET LOCAL ledger.maintenance = 'on'"))
        await world.session.execute(update(model).values(mode="live"))
    await world.session.commit()
    world.pay.context.mode = PaymentMode.live
    assert _code(await world.prepare()) == (409, "PAYOUT_ACCOUNT_NOT_READY")

    async def save(**changes: Any) -> None:
        r = await world.client.put(
            "/api/v1/provider/payout-details", headers=world.business, json=SAVE | changes
        )
        assert r.status_code == 200, r.text

    await save()
    r = await world.prepare()
    assert _code(r) == (409, "PAYOUT_ACCOUNT_NOT_READY")
    assert "paused_until" in r.json()["error"]["details"]
    later = utc_now() + timedelta(days=4)
    world.pay.context.clock = lambda: later
    draft = await world.draft()
    assert (draft["account_last4"], draft["mode"]) == ("0002", "live")
    await save(account_holder="Somebody Else")  # the last characters are the same
    seen = (await world.team("GET", f"/{draft['id']}")).json()
    assert seen["change"] == {"total_now": SHARE, "bookings": 0, "account": True}
    assert _code(await world.issue(draft)) == (409, "PAYOUT_CHANGED")
    r = await world.issue(draft, already_sent=True)
    assert r.json()["number"] == f"PO-{later.year}-0001"


async def test_a_test_payout_shows_the_account_but_waits_for_nothing(world: PayoutWorld) -> None:
    await world.ended()
    r = await world.client.put("/api/v1/provider/payout-details", headers=world.business, json=SAVE)
    assert r.status_code == 200
    ready = (await world.team("GET", f"/ready/{world.provider_id}")).json()
    assert ready["payout_details"]["last4"] == "0002"
    assert (await world.sent())["account_last4"] == "0002"


@pytest.mark.parametrize(("days", "ok"), [(-61, False), (-60, True), (2, False)])
async def test_the_day_of_the_transfer(world: PayoutWorld, days: int, ok: bool) -> None:
    await world.ended()
    day = f"{utc_now() + timedelta(days=days):%Y-%m-%d}"
    r = await world.issue(await world.draft(), transfer_date=day)
    assert _code(r) == (422, "TRANSFER_DATE_INVALID") if not ok else r.status_code == 200


# --- the provider's answer ---


async def test_a_problem_and_its_answer(
    world: PayoutWorld, drain: Any, outbox: list[tuple[str, str, str]]
) -> None:
    await world.ended()
    sent = await world.sent()
    path = f"/{sent['id']}"
    r = await world.mine("POST", f"{path}/report-problem", note="Only half of it came.")
    assert (r.status_code, r.json()["status"]) == (200, "problem")
    assert [kind for kind, _, _ in world.pay.alerts] == ["payout_problem"]
    assert _code(await world.mine("POST", f"{path}/report-problem", note="Hello?"))[0] == 409
    r = await world.team("GET", needs_attention=True)
    assert [p["id"] for p in r.json()["items"]] == [sent["id"]] and r.json()["page"]["total"] == 1
    await drain()
    stmt = select(Notification).where(Notification.type == "payout_problem_admin")
    [notice] = (await world.session.execute(stmt)).scalars()
    assert notice.link == f"/admin/payouts/{sent['id']}" and "half" not in notice.body

    r = await world.team("POST", f"{path}/solve", note="The bank took a second day.")
    assert (r.json()["status"], r.json()["problem_note"]) == ("issued", "Only half of it came.")
    assert _code(await world.team("POST", f"{path}/solve", note="Again")) == (
        409, "INVALID_STATE_TRANSITION",
    )  # fmt: skip
    await drain()
    [body] = [b for _, s, b in outbox if s == f"About your payout {sent['number']}"]
    assert "The bank took a second day." in body
    own = (await world.mine(path=path)).json()
    assert own["solved_note"] == "The bank took a second day."
    # Again, with other words, and then it arrives after all.
    again = await world.mine("POST", f"{path}/report-problem", note="Still not here.")
    assert again.json()["solved_note"] is None
    assert (await world.mine("POST", f"{path}/confirm")).json()["status"] == "confirmed"
    assert (await world.team("GET", needs_attention=True)).json()["items"] == []


async def test_one_reminder_after_a_week(
    world: PayoutWorld,
    drain: Any,
    outbox: Any,
    in_test: Any,  # noqa: F811
) -> None:
    await world.ended()
    sent = await world.sent()
    context = world.pay.context
    assert await remind(in_test, context) == 0
    now = utc_now()
    context.clock = lambda: now + timedelta(days=7, minutes=1)
    assert await remind(in_test, context) == 1
    assert await remind(in_test, context) == 0
    await drain()
    assert [s for _, s, _ in outbox if "arrive?" in s] == [
        f"Did your payout {sent['number']} arrive?"
    ]


async def test_an_answer_needs_no_reminder(world: PayoutWorld, in_test: Any) -> None:  # noqa: F811
    await world.ended()
    sent = await world.sent()
    await world.mine("POST", f"/{sent['id']}/confirm")
    now = utc_now()
    world.pay.context.clock = lambda: now + timedelta(days=8)
    assert await remind(in_test, world.pay.context) == 0


# --- the bank's confirmation ---


async def _upload(world: PayoutWorld, drain: Any, headers: Any, purpose: str) -> Any:
    pdf = purpose == "payout_proof"
    data = b"%PDF-1.4 a transfer" if pdf else image_bytes("PNG")
    r = await world.client.post(
        "/api/v1/media/uploads",
        headers=headers,
        json={
            "purpose": purpose,
            "filename": "transfer.pdf" if pdf else "transfer.png",
            "content_type": "application/pdf" if pdf else "image/png",
            "size_bytes": len(data),
        },
    )
    if r.status_code != 201:
        return r
    await world.client.put(r.json()["upload"]["url"], headers=headers, content=data)
    await drain()
    return r.json()["media_id"]


@pytest.mark.parametrize("purpose", ["payout_proof", "payout_proof_image"])
async def test_the_confirmation_is_for_both_sides_only(
    world: PayoutWorld, drain: Any, purpose: str
) -> None:
    await world.ended()
    proof_id = await _upload(world, drain, world.admin, purpose)
    receipt = (await world.issue(await world.draft(), proof_id=proof_id)).json()
    assert receipt["proof"]["id"] == proof_id and receipt["proof"]["urls"]
    other = await make_provider(world.session)
    await world.session.commit()
    file = f"/api/v1/media/{proof_id}"
    for headers, status in ((world.business, 200), (world.admin, 200), (world.headers, 404),
                            (auth_headers(other), 404)):  # fmt: skip
        assert (await world.client.get(file, headers=headers)).status_code == status
    # Without the file the receipt is still the receipt.
    r = await world.client.request(
        "DELETE", f"/api/v1/admin/media/{proof_id}", headers=world.admin,
        json={"reason_code": "personal_data"},
    )  # fmt: skip
    assert r.status_code == 204, r.text
    own = (await world.mine(path=f"/{receipt['id']}")).json()
    assert own["proof"] is None and own["number"] == receipt["number"]


async def test_another_file_is_no_confirmation(world: PayoutWorld, drain: Any) -> None:
    r = await _upload(world, drain, world.business, "payout_proof")
    assert _code(r) == (403, "FORBIDDEN")
    await world.ended()
    draft = await world.draft()
    me = (await world.client.get("/api/v1/me", headers=world.admin)).json()
    admin = await world.session.get_one(User, UUID(me["id"]))
    avatar = await make_media(world.session, admin, purpose="avatar")
    await world.session.commit()
    r = await world.issue(draft, proof_id=str(avatar.id))
    assert _code(r) == (422, "MEDIA_WRONG_PURPOSE")
    await world.session.rollback()  # as at the end of every request
    r = await world.issue(draft, proof_id=world.provider_id)
    assert _code(r) == (404, "NOT_FOUND")


# --- lists, old drafts and the payment company ---


async def test_the_lists(world: PayoutWorld) -> None:
    for _ in range(3):
        await world.ended()
        await world.sent()
    await world.ended()
    draft = await world.draft()
    r = await world.team("GET", limit=2)
    assert (len(r.json()["items"]), r.json()["page"]["total"]) == (2, 4)
    assert r.json()["items"][0]["id"] == draft["id"]
    rest = await world.team("GET", limit=2, cursor=r.json()["page"]["next_cursor"])
    assert (len(rest.json()["items"]), rest.json()["page"]["next_cursor"]) == (2, None)
    assert [p["id"] for p in (await world.team("GET", status="draft")).json()["items"]] == [
        draft["id"]
    ]
    other = await make_provider(world.session)
    await world.session.commit()
    r = await world.client.get("/api/v1/provider/payouts", headers=auth_headers(other))
    assert r.json()["items"] == []
    assert len((await world.mine()).json()["items"]) == 3
    old = utc_now() - timedelta(days=8)
    await world.session.execute(
        update(Payout).where(Payout.status == "draft").values(created_at=old)
    )
    await world.session.commit()
    [stale] = (await world.team("GET", needs_attention=True)).json()["items"]
    assert (stale["id"], stale["stale"]) == (draft["id"], True)


async def test_whether_the_payment_company_has_sent_the_money(world: PayoutWorld) -> None:
    for _ in range(3):
        await world.ended()
    draft = await world.draft()

    async def ask() -> Any:
        r = await world.team("POST", f"/{draft['id']}/settlement")
        assert r.status_code == 200, r.text
        return r.json()

    assert await ask() == {"settled": 0, "not_settled": 0, "unknown": 3}
    orders = list(world.pay.gateway.orders.values())
    for order, settled in zip(orders, (True, False, None), strict=True):
        order.transactions = [dataclasses.replace(order.transactions[0], settled=settled)]
    assert await ask() == {"settled": 1, "not_settled": 1, "unknown": 1}


async def test_every_admin_hears_of_a_problem_once(world: PayoutWorld, drain: Any) -> None:
    await make_user(world.session, role=UserRole.admin)
    await world.session.commit()
    await world.ended()
    sent = await world.sent()
    await world.mine("POST", f"/{sent['id']}/report-problem", note="Nothing came.")
    await drain()
    await drain()
    stmt = select(Notification).where(Notification.type == "payout_problem_admin")
    assert len(list((await world.session.execute(stmt)).scalars())) == 2
