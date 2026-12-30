"""Paymob is silent, or its messages come twice, late or never. After each test the lab compares
Paymob's own record with our ledger."""

import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from lab import BACK_TO_NORMAL, REQUEST_LIMIT, SLACK, Lab, wait_until


@pytest.mark.parametrize("how", ["freeze", "cut"])
def test_silent_when_somebody_wants_to_pay(lab: Lab, how: str) -> None:
    trip, booking = lab.accepted()
    before = lab.asked("intention")
    getattr(lab.ways["paymob"], how)()
    started = time.monotonic()
    answer = lab.open_page(trip, booking)
    assert time.monotonic() - started < REQUEST_LIMIT + SLACK
    assert (answer.status_code, answer.json()["error"]["code"]) == (
        409,
        "PAYMENT_UNAVAILABLE",
    )
    assert lab.asked("intention") == before, "Paymob was asked, so nothing was broken"
    assert lab.status(trip, booking) == "awaiting_payment"

    lab.ways["paymob"].mend()
    wait_until(
        "the payment page opens",
        lambda: lab.open_page(trip, booking).status_code == 200,
        BACK_TO_NORMAL,
    )
    lab.deliver(lab.pay(lab.order_of(booking)))
    assert lab.status(trip, booking) == "accepted"


def test_the_answer_with_the_page_is_lost(lab: Lab) -> None:
    """Paymob made an order that we know nothing of. The payer never sees its page."""
    trip, booking = lab.accepted()
    before = lab.asked("intention")
    lab.lose_next("intention")
    assert lab.open_page(trip, booking).status_code == 409
    assert lab.asked("intention") == before + 1, "it was asked twice for one page"
    assert lab.open_page(trip, booking).status_code == 200
    lab.deliver(lab.pay(lab.order_of(booking)))
    assert lab.status(trip, booking) == "accepted"


def test_the_message_comes_many_times(lab: Lab) -> None:
    trip, booking = lab.accepted()
    assert lab.open_page(trip, booking).status_code == 200
    message = lab.pay(lab.order_of(booking))
    with ThreadPoolExecutor() as pool:
        answers = [pool.submit(lab.deliver, message) for _ in range(5)]
    assert {answer.result().status_code for answer in answers} == {200}
    assert lab.deliver(message).status_code == 200
    assert lab.status(trip, booking) == "accepted"
    entries = lab.sql(f"""SELECT count(*) FROM ledger_transfers t JOIN payments p
        ON p.id = t.payment_id WHERE p.reference_id = '{booking}' AND t.from_account = 'gateway'""")
    assert entries == "1"


def test_the_message_comes_when_it_is_too_late(lab: Lab) -> None:
    """The booking gave its places back, so the money goes back too."""
    trip, booking = lab.accepted()
    assert lab.open_page(trip, booking).status_code == 200
    order = lab.order_of(booking)
    lab.overdue(booking)
    lab.tick()
    assert lab.status(trip, booking) == "expired"
    assert lab.deliver(lab.pay(order)).status_code == 200
    assert lab.status(trip, booking) == "expired"
    wait_until("the money went back", lambda: lab.refund_of(booking) == "done")


def test_the_message_never_comes(lab: Lab) -> None:
    """The scheduled jobs ask Paymob before they give a place away. While it is silent, the
    booking waits."""
    trip, booking = lab.accepted()
    assert lab.open_page(trip, booking).status_code == 200
    lab.pay(lab.order_of(booking))
    lab.overdue(booking)

    lab.ways["paymob"].freeze()
    failed = lab.logged("payment_ask_failed")
    lab.tick()
    assert lab.logged("payment_ask_failed") > failed, "Paymob wasn't asked"
    assert lab.status(trip, booking) == "awaiting_payment"

    lab.ways["paymob"].mend()

    def accepted() -> bool:
        lab.tick()
        return lab.status(trip, booking) == "accepted"

    wait_until("the payment is found", accepted)


def test_the_payer_comes_back_before_the_message(lab: Lab) -> None:
    trip, booking = lab.accepted()
    assert lab.open_page(trip, booking).status_code == 200
    message = lab.pay(lab.order_of(booking))
    answer = lab.ask("POST", f"/bookings/{booking}/payment/check", trip.token)
    assert answer.status_code == 200, answer.text
    assert lab.status(trip, booking) == "accepted"
    assert lab.deliver(message).status_code == 200


def test_silent_after_a_refund_was_sent(lab: Lab) -> None:
    """Paymob returned the money, and its answer never arrived. A second refund would return it
    twice."""
    sent, questions = lab.asked("refund"), lab.asked("transaction")
    lab.lose_next("refund")
    _, booking = lab.cancelled()
    wait_until("the refund was sent", lambda: lab.asked("refund") == sent + 1)
    wait_until("nobody waits for its answer", lambda: refund_problem(lab, booking) != "")
    assert lab.refund_of(booking) == "sending"

    lab.later(hours=1)
    lab.tick()
    wait_until("it is known to be done", lambda: lab.refund_of(booking) == "done")
    assert lab.asked("refund") == sent + 1, "the money was sent back twice"
    assert lab.asked("transaction") >= questions + 2, "it wasn't asked first"


@pytest.mark.parametrize("how", ["freeze", "cut"])
def test_silent_before_a_refund_is_sent(lab: Lab, how: str) -> None:
    trip, booking = lab.paid()
    sent = lab.asked("refund")
    getattr(lab.ways["paymob"], how)()
    answer = lab.ask("POST", f"/bookings/{booking}/cancel", trip.token)
    assert answer.status_code == 200, "cancelling doesn't need Paymob"
    wait_until("it was tried", lambda: refund_problem(lab, booking) != "")
    assert lab.asked("refund") == sent

    lab.ways["paymob"].mend()

    def done() -> bool:
        lab.later(hours=1)
        lab.tick()
        return lab.refund_of(booking) == "done"

    wait_until("the money went back", done, 90)
    assert lab.asked("refund") == sent + 1


def refund_problem(lab: Lab, booking: str) -> str:
    return lab.sql(f"""
        SELECT coalesce(r.problem, '') FROM payment_refunds r JOIN payments p ON p.id = r.payment_id
        WHERE p.reference_id = '{booking}'""")
