"""What a provider earns: the ledger, the wait, what stops it, and the bank details."""

from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, or_, select, text, update
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.payments import PaymentMode
from app.core.clock import utc_now
from app.core.jobs import count_item_failures
from app.gateway import RateLimiter
from app.modules.audit.models import AuditEvent
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.payments import ledger
from app.modules.payments.ledger import catch_up, check_ledger
from app.modules.payments.models import (
    LedgerTransfer,
    Payment,
    PaymentEarning,
    PaymentRefund,
    PayoutDetails,
)
from app.modules.payments.vault import Vault
from app.modules.settings.models import PlatformSetting
from app.modules.users.models import ApprovalStatus, User
from tests.conftest import allow_ledger_changes
from tests.factories import DEFAULT_PASSWORD, make_provider, make_tour_date
from tests.helpers import auth_headers
from tests.integration.test_payments import _code
from tests.integration.test_refunds import HALF, Refunds
from tests.payments import Payments

S = BookingStatus
IBAN = "EG380019000500000000263180002"
ACCOUNT = {"account_holder": "Nile Trips LLC", "bank_name": "Banque Misr", "iban": IBAN}
SAVE = ACCOUNT | {"password": DEFAULT_PASSWORD}


class Earnings(Refunds):
    async def setup(self) -> None:
        await super().setup()
        self.business = auth_headers(self.provider)
        self.past = await make_tour_date(self.session, self.tour, days_from_now=-3)
        await self.session.commit()

    async def happened(self, **fields: Any) -> Booking:
        """Paid, and its tour has started."""
        booking = await self.paid(**fields)
        booking.tour_date_id = self.past.id
        await self.session.commit()
        return booking

    async def end(self, booking: Booking, how: str = "complete") -> None:
        r = await self.client.post(
            f"/api/v1/provider/bookings/{booking.id}/{how}", headers=self.business
        )
        assert r.status_code == 200, r.text

    async def as_admin(self, booking: Booking, **json: Any) -> None:
        r = await self.client.patch(
            f"/api/v1/admin/bookings/{booking.id}", headers=self.admin, json=json
        )
        assert r.status_code == 200, r.text

    async def balance(self) -> dict[str, Any]:
        r = await self.client.get("/api/v1/provider/balance", headers=self.business)
        assert r.status_code == 200, r.text
        return r.json()  # type: ignore[no-any-return]

    async def numbers(self) -> dict[str, str]:
        """The parts of the balance that aren't zero."""
        found = await self.balance()
        names = ("upcoming", "waiting", "on_hold", "ready", "paid_out")
        return {name: found[name] for name in names if found[name] != "0.00"}

    async def listed(self, **query: Any) -> list[Any]:
        r = await self.client.get("/api/v1/provider/earnings", headers=self.business, params=query)
        assert r.status_code == 200, r.text
        return r.json()["items"]  # type: ignore[no-any-return]

    async def wait(self, days: int) -> None:
        r = await self.client.patch(
            "/api/v1/admin/settings", headers=self.admin, json={"payout_wait_days": days}
        )
        assert r.status_code == 200, r.text

    async def earning(self, booking: Booking) -> PaymentEarning:
        payment = await self.payment(booking)
        stmt = select(PaymentEarning).where(PaymentEarning.payment_id == payment.id)
        stmt = stmt.execution_options(populate_existing=True)
        return (await self.session.execute(stmt)).scalar_one()

    async def accounts(self) -> dict[str, int]:
        """What is in each account, from the rows alone."""
        L = LedgerTransfer
        found: dict[str, int] = {}
        for column, sign in ((L.to_account, 1), (L.from_account, -1)):
            rows = await self.session.execute(
                select(column, func.sum(L.amount_minor)).group_by(column)
            )
            for account, amount in rows:
                found[account] = found.get(account, 0) + sign * int(amount)
        assert sum(found.values()) == 0
        return {name: amount for name, amount in found.items() if amount}


@pytest.fixture
async def world(app: FastAPI, client: AsyncClient, db_session: AsyncSession) -> Earnings:
    pay = Payments(vault=Vault(["a-key-only-for-tests-with-enough-characters"]))
    app.state.payments = pay.context
    w = Earnings(client, db_session, pay)
    await w.setup()
    return w


@pytest.fixture
def in_test(app: FastAPI) -> async_sessionmaker[AsyncSession]:
    maker: async_sessionmaker[AsyncSession] = app.state.worker.sessions
    return maker


@pytest.fixture(autouse=True)
async def _it_adds_up(world: Earnings, in_test: Any) -> Any:
    """After every test: the ledger fits the payments, and nothing was forgotten."""
    yield
    assert await catch_up(in_test, world.pay.context) == 0
    assert await check_ledger(in_test, world.pay.context) == 0


# --- from paid to ready ----------------------------------------------------------------------


async def test_a_completed_booking_waits_and_is_then_ready(world: Earnings) -> None:
    before = await world.balance()
    assert (before["mode"], before["currency"], before["wait_days"]) == ("test", "EGP", 14)
    assert await world.numbers() == {} and await world.listed() == []

    booking = await world.happened()
    assert await world.numbers() == {"upcoming": "4500.00"}
    assert await world.accounts() == {"gateway": -500_000, "held": 500_000}
    assert await world.listed() == []

    await world.end(booking)
    assert await world.numbers() == {"waiting": "4500.00"}
    assert await world.accounts() == {
        "gateway": -500_000, "payee": 450_000, "commission": 50_000,
    }  # fmt: skip
    [row] = await world.listed()
    assert (row["paid"], row["kept"], row["commission"], row["share"]) == (
        "5000.00", "5000.00", "500.00", "4500.00",
    )  # fmt: skip
    assert (row["booking_id"], row["outcome"], row["state"]) == (
        str(booking.id), "completed", "waiting",
    )  # fmt: skip
    assert (row["contact_name"], row["tour_title"]) == (booking.contact_name, world.tour.title)
    earning = await world.earning(booking)
    assert earning.closed_at == booking.completed_at
    assert earning.ready_at == earning.closed_at + timedelta(days=14)
    assert (await world.balance())["next_ready_at"] == row["ready_at"]

    clock = {"now": earning.ready_at - timedelta(seconds=1)}
    world.pay.context.clock = lambda: clock["now"]
    assert await world.numbers() == {"waiting": "4500.00"}
    clock["now"] = earning.ready_at
    assert await world.numbers() == {"ready": "4500.00"}
    assert [r["state"] for r in await world.listed(state="ready")] == ["ready"]
    assert await world.listed(state="waiting") == []
    assert (await world.balance())["next_ready_at"] is None


async def test_a_no_show_and_a_late_cancellation_count_too(world: Earnings) -> None:
    await world.wait(0)
    missed = await world.happened()
    await world.end(missed, "no-show")
    assert await world.numbers() == {"ready": "4500.00"}
    late = await world.paid(cancellation_terms=HALF)
    assert (await world.cancel(late, "50.00")).status_code == 200
    assert await world.numbers() == {"ready": "6750.00"}
    earning = await world.earning(late)
    assert (earning.closed_at, earning.kept_minor) == (late.cancelled_at, 250_000)
    # The other half is held until it has gone back.
    assert (await world.accounts())["held"] == 250_000
    assert [r["outcome"] for r in await world.listed()] == ["cancelled", "no_show"]


async def test_the_other_half_leaves_with_its_refund(world: Earnings, drain: Any) -> None:
    booking = await world.paid(cancellation_terms=HALF)
    await world.cancel(booking, "50.00")
    await drain()
    assert await world.accounts() == {
        "gateway": -250_000, "payee": 225_000, "commission": 25_000,
    }  # fmt: skip


async def test_a_free_cancellation_earns_nothing(world: Earnings, drain: Any) -> None:
    booking = await world.paid()
    await world.cancel(booking)
    assert await world.numbers() == {} and await world.listed() == []
    await drain()
    assert await world.accounts() == {}


async def test_a_correction_changes_nothing(world: Earnings) -> None:
    booking = await world.happened()
    await world.end(booking, "no-show")
    first = await world.earning(booking)
    values = (first.closed_at, first.ready_at, first.revision)
    await world.wait(3)
    await world.as_admin(booking, status="completed")
    await world.as_admin(booking, status="no_show")
    again = await world.earning(booking)
    assert (again.closed_at, again.ready_at, again.revision) == values
    assert await world.numbers() == {"waiting": "4500.00"}


async def test_a_booking_paid_on_the_day_earns_nothing_here(world: Earnings) -> None:
    from tests.factories import make_booking

    booking = await make_booking(
        world.session, world.traveler, world.tour, world.past, status=S.accepted
    )
    await world.session.commit()
    await world.end(booking)
    assert await world.numbers() == {}


async def test_a_payment_that_came_too_late_earns_nothing(world: Earnings, drain: Any) -> None:
    booking = await world.waiting()
    await world.call(booking)
    found = world.pay.pay()
    await world.cancel(booking)
    assert await world.tell(found) == "paid_late"
    assert await world.numbers() == {}
    await drain()
    assert await world.accounts() == {}
    assert await world.numbers() == {}


# --- what stops it ---------------------------------------------------------------------------


async def test_a_problem_report_holds_it_until_our_team_has_looked(world: Earnings) -> None:
    booking = await world.happened()
    await world.end(booking, "no-show")
    ready_at = (await world.earning(booking)).ready_at
    r = await world.client.post(
        f"/api/v1/bookings/{booking.id}/report-problem",
        headers=world.headers,
        json={"note": "I was there."},
    )
    assert r.status_code == 200, r.text
    assert await world.numbers() == {"on_hold": "4500.00"}
    world.pay.context.clock = lambda: ready_at + timedelta(days=30)
    assert await world.numbers() == {"on_hold": "4500.00"}
    assert [r["state"] for r in await world.listed(state="on_hold")] == ["on_hold"]
    await world.as_admin(booking, hold=False)
    assert await world.numbers() == {"ready": "4500.00"}


async def test_a_suspended_provider_is_frozen(world: Earnings) -> None:
    await world.wait(0)
    await world.end(await world.happened())
    assert world.provider.provider_profile is not None
    world.provider.provider_profile.approval_status = ApprovalStatus.suspended
    await world.session.commit()
    assert await world.numbers() == {"on_hold": "4500.00"}
    r = await world.client.put("/api/v1/provider/payout-details", headers=world.business, json=SAVE)
    assert _code(r) == (403, "PROVIDER_SUSPENDED")


# --- refunds ---------------------------------------------------------------------------------


async def test_a_refund_afterwards_takes_from_both(world: Earnings, drain: Any) -> None:
    booking = await world.happened()
    await world.end(booking)
    assert (await world.give(booking, "1000.01", "5000.00")).status_code == 200
    # At once, not only when it has arrived: it could be paid out meanwhile.
    assert await world.numbers() == {"waiting": "3599.99"}
    assert (await world.accounts())["held"] == 100_001
    await drain()
    assert await world.accounts() == {
        "gateway": -399_999, "payee": 359_999, "commission": 40_000,
    }  # fmt: skip
    await world.give(booking, "3999.99", "3999.99")
    await drain()
    assert await world.accounts() == {} and await world.numbers() == {}
    assert [r["share"] for r in await world.listed()] == ["0.00"]


async def test_a_refund_before_the_end_counts(world: Earnings, drain: Any) -> None:
    booking = await world.happened()
    await world.give(booking, "1000.00", "5000.00")
    assert await world.numbers() == {"upcoming": "3600.00"}
    await drain()
    await world.end(booking)
    assert await world.numbers() == {"waiting": "3600.00"}


async def _give_up(world: Earnings) -> PaymentRefund:
    stuck = update(PaymentRefund).where(PaymentRefund.status == "due")
    await world.session.execute(stuck.values(status="needs_attention"))
    await world.session.commit()
    [refund] = [r for r in await world.rows() if r.status == "needs_attention"]
    return refund


async def test_money_returned_another_way_becomes_ours(world: Earnings, drain: Any) -> None:
    booking = await world.happened()
    await world.end(booking)
    await world.give(booking, "1000.00", "5000.00")
    await world.decide(await _give_up(world), "finish")
    assert await world.accounts() == {
        "gateway": -500_000, "payee": 360_000, "commission": 40_000, "platform": 100_000,
    }  # fmt: skip
    # It turns out that it never got there, so all of it goes back through Paymob after all.
    assert (await world.give(booking, "5000.00", "5000.00")).status_code == 200
    await drain()
    assert await world.accounts() == {}


async def test_money_held_for_another_booking_stays_there(world: Earnings, drain: Any) -> None:
    booking = await world.happened()
    await world.end(booking)
    await world.give(booking, "1000.00", "5000.00")
    await world.paid()  # its money is held at the same time
    await world.decide(await _give_up(world), "finish")
    assert (await world.give(booking, "5000.00", "5000.00")).status_code == 200
    await drain()
    assert await world.accounts() == {"gateway": -500_000, "held": 500_000}


async def test_less_went_back_than_was_asked(world: Earnings) -> None:
    """An admin settles a stuck refund with what the dashboard says."""
    booking = await world.happened()
    await world.end(booking)
    await world.give(booking, "2000.00", "5000.00")
    refund = await _give_up(world)
    await world.pay.gateway.refund(refund.transaction_id, 50_000)
    assert (await world.decide(refund, "finish")).status_code == 200
    assert await world.numbers() == {"waiting": "4050.00"}
    # But of a booking that was free to cancel, the provider never gets anything.
    other = await world.paid()
    await world.cancel(other)
    refund = await _give_up(world)
    await world.pay.gateway.refund(refund.transaction_id, 300_000)
    assert (await world.decide(refund, "finish")).status_code == 200
    assert await world.numbers() == {"waiting": "4050.00"}
    assert (await world.accounts())["held"] == 200_000  # still owed to the traveler


async def test_a_second_payment_is_nobodys(world: Earnings, drain: Any) -> None:
    booking = await world.happened()
    [order] = world.pay.gateway.orders.values()
    second = world.pay.pay()
    assert len(order.transactions) == 2
    assert await world.tell(second) == "paid_twice"
    await drain()
    await world.end(booking)
    assert await world.accounts() == {
        "gateway": -500_000, "payee": 450_000, "commission": 50_000,
    }  # fmt: skip


# --- real money ------------------------------------------------------------------------------


async def test_real_money_always_waits_14_days(world: Earnings) -> None:
    await world.wait(0)
    booking = await world.happened()
    payment = await world.payment(booking)
    payment.mode = "live"
    await world.session.execute(text("SET LOCAL ledger.maintenance = 'on'"))
    await world.session.execute(update(LedgerTransfer).values(mode="live"))
    await world.session.commit()
    await world.end(booking)
    earning = await world.earning(booking)
    assert earning.ready_at == earning.closed_at + timedelta(days=14)
    assert await world.numbers() == {}  # test mode shows nothing of it
    world.pay.context.mode = PaymentMode.live
    assert await world.numbers() == {"waiting": "4500.00"}
    assert (await world.balance())["wait_days"] == 14
    r = await world.client.patch(
        "/api/v1/admin/settings", headers=world.admin, json={"payout_wait_days": 13}
    )
    assert _code(r) == (422, "PAYOUT_WAIT_TOO_SHORT")
    await world.wait(14)


async def test_the_numbers_stay_while_payments_are_off(world: Earnings) -> None:
    await world.end(await world.happened())
    gateway = world.pay.context.gateway
    world.pay.context.gateway = world.pay.context.mode = None
    assert await world.numbers() == {"waiting": "4500.00"}
    world.pay.context.gateway, world.pay.context.mode = gateway, PaymentMode.test


# --- the ledger itself -----------------------------------------------------------------------


async def test_what_is_missing_is_added_once(world: Earnings, in_test: Any, drain: Any) -> None:
    """Payments from before the ledger, and what the version before handles during a deploy."""
    done = await world.happened()
    await world.end(done)
    half = await world.paid(cancellation_terms=HALF)
    await world.cancel(half, "50.00")
    free = await world.paid()
    await world.cancel(free)
    await world.paid()
    await drain()
    accounts, numbers = await world.accounts(), await world.numbers()
    await allow_ledger_changes(world.session)
    await world.session.execute(text("DELETE FROM ledger_transfers"))
    await world.session.execute(text("DELETE FROM payment_earnings"))
    await world.session.execute(text("UPDATE payment_refunds SET in_ledger = false"))
    await world.session.execute(text("SET LOCAL ledger.maintenance = 'off'"))
    await world.session.commit()
    assert await world.accounts() == {}
    assert await check_ledger(in_test, world.pay.context) == 4
    assert await catch_up(in_test, world.pay.context) == 4
    assert (await world.accounts(), await world.numbers()) == (accounts, numbers)
    earning = await world.earning(done)
    assert earning.closed_at == done.completed_at
    assert await catch_up(in_test, world.pay.context) == 0


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE ledger_transfers SET amount_minor = 1",
        "DELETE FROM ledger_transfers",
        "TRUNCATE ledger_transfers",
    ],
)
async def test_nobody_edits_a_row(world: Earnings, statement: str) -> None:
    await world.paid()
    with pytest.raises(DBAPIError, match="append-only"):
        async with world.session.begin_nested():
            await world.session.execute(text(statement))


async def test_a_payment_that_cannot_be_settled_is_noticed(
    world: Earnings, in_test: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its rows fit each other, so comparing them finds nothing."""
    booking = await world.happened()
    booking.status, booking.completed_at = S.completed, utc_now()
    await world.session.commit()

    async def broken(*_: Any) -> None:
        raise RuntimeError

    with monkeypatch.context() as patch:
        patch.setattr(ledger, "close_payment", broken)
        with count_item_failures() as failures:
            assert await catch_up(in_test, world.pay.context) == 0
        assert failures.count == 1
        assert await check_ledger(in_test, world.pay.context) == 1
    [(kind, _, text_)] = world.pay.alerts
    assert kind == "ledger_behind" and str((await world.payment(booking)).id) in text_
    assert await catch_up(in_test, world.pay.context) == 1
    assert await world.numbers() == {"waiting": "4500.00"}


async def test_looking_for_unsettled_payments_never_lists_all_closed_bookings(
    world: Earnings,
) -> None:
    """That list outgrows a query's memory one day, and the check then runs into its time limit."""
    closed = world.pay.context.payables.closed("booking", Payment.reference_id)
    query = select(Payment.id).where(or_(closed, Payment.paid_at.is_(None)))
    await world.session.execute(text("SET LOCAL enable_seqscan = off"))
    await world.session.execute(text("SET LOCAL enable_bitmapscan = off"))
    compiled = query.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
    plan = "\n".join((await world.session.scalars(text(f"EXPLAIN {compiled}"))).all())
    assert "= payments.reference_id" in plan, plan


async def test_a_difference_is_noticed(world: Earnings, in_test: Any) -> None:
    booking = await world.happened()
    await world.end(booking)
    change = text("UPDATE payment_earnings SET kept_minor = kept_minor + :by,"
                  " share_minor = share_minor + :by, limit_minor = limit_minor + :by")  # fmt: skip
    await world.session.execute(change, {"by": 5})
    await world.session.commit()
    assert await check_ledger(in_test, world.pay.context) == 1
    [(kind, _, body)] = world.pay.alerts
    assert kind == "ledger_mismatch" and str((await world.payment(booking)).id) in body
    await world.session.execute(change, {"by": -5})
    await world.session.commit()


# --- who sees what ---------------------------------------------------------------------------


async def test_an_open_payment_page_is_no_money_yet(world: Earnings) -> None:
    assert (await world.call(await world.waiting())).status_code == 200
    assert await world.numbers() == {}


async def test_everybody_sees_their_own(world: Earnings) -> None:
    await world.end(await world.happened())
    other = await make_provider(world.session)
    await world.session.commit()
    for path in ("balance", "earnings"):
        r = await world.client.get(f"/api/v1/provider/{path}", headers=auth_headers(other))
        assert "4500.00" not in r.text
    assert world.provider.provider_profile is not None
    url = f"/api/v1/admin/providers/{world.provider.provider_profile.id}/balance"
    r = await world.client.get(url, headers=world.admin)
    assert r.json() == await world.balance()


async def test_our_team_ends_a_report_by_completing_the_booking(world: Earnings) -> None:
    booking = await world.happened()
    r = await world.client.post(
        f"/api/v1/bookings/{booking.id}/report-problem",
        headers=world.headers,
        json={"note": "The guide came late."},
    )
    assert r.status_code == 200, r.text
    await world.as_admin(booking, status="completed")
    booking = await world.reload(booking)
    assert (booking.status, booking.completed_by) == (S.completed, "admin")
    assert booking.completion_held_at is None and booking.completion_hold_note is None


async def test_after_a_correction_it_was_our_team_that_closed_it(world: Earnings) -> None:
    booking = await world.happened()
    await world.end(booking, "no-show")
    await world.as_admin(booking, status="completed")
    assert (await world.reload(booking)).completed_by == "admin"


async def test_the_list_has_pages(world: Earnings) -> None:
    ids = []
    for _ in range(3):
        booking = await world.happened()
        await world.end(booking)
        ids.append(str(booking.id))
    r = await world.client.get("/api/v1/provider/earnings?limit=2", headers=world.business)
    first = [row["booking_id"] for row in r.json()["items"]]
    rest = await world.listed(limit=2, cursor=r.json()["page"]["next_cursor"])
    assert first + [row["booking_id"] for row in rest] == ids[::-1]


# --- the bank account ------------------------------------------------------------------------


async def _put(world: Earnings, **changes: Any) -> Any:
    return await world.client.put(
        "/api/v1/provider/payout-details", headers=world.business, json=SAVE | changes
    )


async def test_the_bank_account_is_saved_and_hidden(
    world: Earnings, drain: Any, outbox: list[tuple[str, str, str]]
) -> None:
    assert (await world.balance())["payout_details"] is None
    r = await _put(world, iban="eg38 0019 0005 0000 0000 2631 8000 2")
    assert r.status_code == 200, r.text
    details = r.json()["payout_details"]
    assert details["last4"] == "0002" and details["paused_until"] > details["changed_at"]
    for secret in (IBAN, "Nile Trips LLC", "Banque Misr"):
        assert secret not in r.text
    row = (await world.session.execute(select(PayoutDetails))).scalar_one()
    assert IBAN not in row.secret and "Misr" not in row.secret

    await drain()
    [(to, subject, body)] = outbox
    assert (to, subject) == (world.provider.email, "Your bank account for payouts was changed")
    assert "ends in 0002" in body and IBAN not in body
    # Pressing Save again is no change.
    assert (await _put(world)).json()["payout_details"] == details
    await drain()
    assert len(outbox) == 1
    world.pay.context.clock = lambda: utc_now() + timedelta(days=3)
    assert (await world.balance())["payout_details"]["paused_until"] is None


async def test_the_password_is_needed_to_change_the_account(world: Earnings) -> None:
    assert _code(await _put(world, password="not this one")) == (403, "WRONG_PASSWORD")
    assert (await world.balance())["payout_details"] is None
    await world.session.execute(
        update(User).where(User.id == world.provider.id).values(password_hash=None)
    )
    await world.session.commit()
    assert _code(await _put(world)) == (409, "PASSWORD_NOT_SET")


async def test_the_account_can_be_changed_a_few_times_a_day(app: FastAPI, world: Earnings) -> None:
    app.state.rate_limiter = RateLimiter(enabled=True)
    for number in range(10):
        assert (await _put(world, bank_name=f"Bank {number}")).status_code == 200
    assert _code(await _put(world, bank_name="One more")) == (429, "RATE_LIMITED")


async def test_the_warning_is_sent_over_the_daily_cap(
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    world: Earnings,
    drain: Any,
    outbox: list[tuple[str, str, str]],
) -> None:
    """Other people can fill the cap, such as with booking requests."""
    monkeypatch.setattr(app.state.settings, "notification_email_daily_cap", 0)
    await _put(world)
    await drain()
    assert [to for to, _, _ in outbox] == [world.provider.email]


async def test_a_new_account_is_not_shown_for_a_transfer_of_real_money(world: Earnings) -> None:
    assert world.provider.provider_profile is not None
    await _put(world)
    world.pay.context.mode = PaymentMode.live
    url = f"/api/v1/admin/providers/{world.provider.provider_profile.id}/payout-details/reveal"
    r = await world.client.post(url, headers=world.admin)
    assert _code(r) == (409, "PAYOUT_ACCOUNT_NOT_READY") and IBAN not in r.text
    world.pay.context.clock = lambda: utc_now() + timedelta(days=3)
    assert (await world.client.post(url, headers=world.admin)).status_code == 200


async def test_an_admin_looks_and_it_is_written_down(world: Earnings) -> None:
    assert world.provider.provider_profile is not None
    provider_id = world.provider.provider_profile.id
    url = f"/api/v1/admin/providers/{provider_id}/payout-details/reveal"
    assert (await world.client.post(url, headers=world.admin)).status_code == 404
    await _put(world)
    r = await world.client.post(url, headers=world.admin)
    assert (r.status_code, r.json()) == (200, ACCOUNT)
    stmt = select(AuditEvent).where(AuditEvent.action.like("payout_details.%"))
    events = list((await world.session.execute(stmt.order_by(AuditEvent.id))).scalars())
    assert [e.action for e in events] == ["payout_details.changed", "payout_details.viewed"]
    assert all((e.entity_type, e.entity_id) == ("provider", provider_id) for e in events)
    assert "0002" not in str([(e.changes, e.metadata_) for e in events])


async def test_a_copied_row_or_another_key_opens_nothing(world: Earnings) -> None:
    assert world.provider.provider_profile is not None
    await _put(world)
    row = (await world.session.execute(select(PayoutDetails))).scalar_one()
    other = await make_provider(world.session)
    assert other.provider_profile is not None
    world.session.add(
        PayoutDetails(
            payee_id=other.provider_profile.id, secret=row.secret, last4="0002",
            changed_at=utc_now(),
        )
    )  # fmt: skip
    await world.session.commit()

    async def reveal(provider_id: Any) -> Any:
        return await world.client.post(
            f"/api/v1/admin/providers/{provider_id}/payout-details/reveal", headers=world.admin
        )

    own = world.provider.provider_profile.id
    assert _code(await reveal(other.provider_profile.id)) == (409, "PAYOUT_DETAILS_UNAVAILABLE")
    old, new = "a-key-only-for-tests-with-enough-characters", "n" * 40
    world.pay.context.vault = Vault([new])
    assert _code(await reveal(own)) == (409, "PAYOUT_DETAILS_UNAVAILABLE")
    world.pay.context.vault = Vault([new, old])  # how a key is replaced
    assert (await reveal(own)).status_code == 200
    changed_at = row.changed_at
    await _put(world)  # the same account again, which moves it to the new key
    world.pay.context.vault = Vault([new])
    assert (await reveal(own)).status_code == 200
    await world.session.refresh(row)
    assert row.changed_at == changed_at


async def test_without_a_key_nothing_is_saved(world: Earnings) -> None:
    world.pay.context.vault = Vault([])
    assert (await world.balance())["can_save_details"] is False
    assert _code(await _put(world)) == (409, "PAYOUT_DETAILS_UNAVAILABLE")
    assert (await world.session.execute(select(PayoutDetails))).first() is None


@pytest.mark.parametrize(
    "iban",
    ["", "EG38", "EG380019000500000000263180003", "38EG0019000500000000263180002", "GB82WEST١٢",
     "EG3800190005000000002631800", IBAN + "0"],
)  # fmt: skip
async def test_a_wrong_iban_is_refused(world: Earnings, iban: str) -> None:
    r = await _put(world, iban=iban)
    assert _code(r) == (422, "VALIDATION_ERROR")
    assert r.json()["error"]["details"][0]["field"] == "iban"


async def test_the_setting_is_only_for_later_closings(world: Earnings) -> None:
    first = await world.happened()
    await world.end(first)
    await world.wait(0)
    second = await world.happened()
    await world.end(second)
    assert await world.numbers() == {"waiting": "4500.00", "ready": "4500.00"}
    stored = await world.session.get(PlatformSetting, "payout_wait_days")
    assert stored is not None and stored.value == 0
