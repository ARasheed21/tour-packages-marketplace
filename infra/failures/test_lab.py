"""The lab itself: with nothing broken, everything works and the rules hold."""

from lab import Lab, wait_until


def test_a_booking_is_paid_and_refunded(lab: Lab) -> None:
    trip, booking = lab.paid()
    answer = lab.ask("POST", f"/bookings/{booking}/cancel", trip.token)
    assert answer.status_code == 200, answer.text
    wait_until("the refund arrived", lambda: lab.asked("refund") >= 1)


def test_the_emails_go_out(lab: Lab) -> None:
    before = lab.asked("email")
    lab.booked()
    wait_until("the provider's email", lambda: lab.asked("email") > before)
