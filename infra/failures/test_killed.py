"""The API is killed in the middle of something, as when the host stops it or it runs out of
memory. After the restart the work is finished, once."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from lab import Lab, Trip, unanswered, wait_until


def killed_in_a_booking(lab: Lab, trip: Trip, *, saving: bool) -> str:
    """How many bookings that left."""
    with ThreadPoolExecutor() as pool, lab.held("bookings", saving=saving, seconds=3):
        first = pool.submit(lab.book, trip)
        lab.wait_for_hold()
        lab.kill()
        assert unanswered(first)
        lab.wait_for_no_hold()
    return lab.sql(f"SELECT count(*) FROM bookings WHERE idempotency_key = '{trip.key}'")


def test_before_a_booking_is_saved(lab: Lab) -> None:
    trip = lab.trip()
    for _ in range(2):  # and again, when the visitor tries again
        assert killed_in_a_booking(lab, trip, saving=False) == "0", "half a booking"
        lab.start_api()
    assert lab.book(trip).status_code == 201


def test_while_a_booking_is_saved(lab: Lab) -> None:
    """Too late to undo it, and nobody was told. `check` looks for a second one."""
    trip = lab.trip()
    assert killed_in_a_booking(lab, trip, saving=True) == "1"
    lab.start_api()
    assert lab.book(trip).status_code == 201


def test_a_deploy_lets_an_open_booking_finish(lab: Lab) -> None:
    """The old version gets a warning. It answers who is waiting, and then goes by itself."""
    trip = lab.trip()
    with ThreadPoolExecutor() as pool, lab.held("bookings", seconds=6):
        booking = pool.submit(lab.book, trip)
        lab.wait_for_hold()
        took = lab.stop_politely()
        assert booking.result().status_code == 201
    assert took < 20, "it was ended by its own limit, or killed"
    lab.start_api()


@pytest.mark.parametrize("saving", [True, False], ids=["while saving", "before saving"])
def test_in_an_event(lab: Lab, saving: bool) -> None:
    """A booking's event becomes the provider's notification."""
    with lab.held("notifications", saving=saving, seconds=3):
        _, booking = lab.booked()
        for _ in range(2):
            lab.wait_for_hold()
            lab.kill()
            lab.wait_for_no_hold()
            # The event is the first thing it does. Waiting until all copies are ready, and known to
            # the balancer, takes longer than the hold, which would then be over.
            lab.begin_api()
            if saving:  # the first commit went through
                break
    lab.start_api()
    wait_until("the event is done", lambda: told_about(lab, booking) == "1")


def told_about(lab: Lab, booking: str) -> str:
    return lab.sql(f"""
        SELECT count(*) FROM notifications n JOIN event_outbox e ON e.id = n.source_event_id
        WHERE e.payload::text LIKE '%{booking}%' AND e.status = 'processed'""")


def test_in_an_email(lab: Lab) -> None:
    """It was sent, but nobody saved that. Email can't be asked, and there is no undo, so the
    choice is between maybe twice and maybe never. It is sent again."""
    sent = lab.asked("email")
    lab.lose_next("email", after=60)
    lab.booked()
    wait_until("the email was sent", lambda: lab.asked("email") == sent + 1)
    lab.kill()
    lab.later(hours=1)  # another worker could still be sending it: its lease has to end
    lab.start_api()
    lab.maybe_twice = True
    wait_until("it was sent again", lambda: lab.asked("email") == sent + 2)


def test_in_a_refund(lab: Lab) -> None:
    sent = lab.asked("refund")
    lab.lose_next("refund", after=60)
    _, booking = lab.cancelled()
    wait_until("the refund was sent", lambda: lab.asked("refund") == sent + 1)
    lab.kill()
    lab.later(hours=1)
    lab.start_api()
    wait_until("it is known to be done", lambda: lab.refund_of(booking) == "done")
    assert lab.asked("refund") == sent + 1, "the money was sent back twice"


def test_in_a_payment_message(lab: Lab) -> None:
    """Paymob gets no answer. If it doesn't send the message again, the payer's own return, or
    the scheduled jobs, find the payment."""
    trip, booking = lab.accepted()
    assert lab.open_page(trip, booking).status_code == 200
    message = lab.pay(lab.order_of(booking))
    with (
        ThreadPoolExecutor() as pool,
        lab.held("ledger_transfers", saving=False, seconds=3),
    ):
        first = pool.submit(lab.deliver, message)
        lab.wait_for_hold()
        lab.kill()
        assert unanswered(first)
        lab.wait_for_no_hold()
    lab.start_api()
    assert lab.status(trip, booking) == "awaiting_payment"
    answer = lab.ask("POST", f"/bookings/{booking}/payment/check", trip.token)
    assert answer.status_code == 200, answer.text
    assert lab.status(trip, booking) == "accepted"
