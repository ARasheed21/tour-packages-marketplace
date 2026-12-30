"""The database is slow, frozen or gone, and connections are lost while a booking is saved."""

import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from lab import BACK_TO_NORMAL, REQUEST_LIMIT, SLACK, Crowd, Lab, wait_until

A_MINUTE = 60


@pytest.fixture(autouse=True)
def maybe_an_email_twice(lab: Lab) -> None:
    """If the database breaks just after an email was sent, that can't be saved, and the email is
    sent again. The worker sends one at a time, so it is one email at most in each test."""
    lab.maybe_twice = True


def broken_for_a_minute(lab: Lab, break_it: Callable[[], None]) -> tuple[Crowd, float]:
    """Visitors go on booking before, during and after. What they saw, and how long until the
    next booking worked."""
    with Crowd(lab) as crowd:
        wait_until("bookings work", lambda: crowd.done >= 3)
        break_it()
        time.sleep(1)  # what was already on its way
        crowd.tries.clear()
        before = crowd.done
        ready_took = []
        for _ in range(6):
            started = time.monotonic()
            answer = lab.http.get("/ready")
            ready_took.append(time.monotonic() - started)
            assert (answer.status_code, answer.json()["error"]["code"]) == (
                503,
                "DB_UNAVAILABLE",
            )
            time.sleep(max(0, A_MINUTE / 6 - ready_took[-1]))
        assert crowd.done == before, "a booking worked, so nothing was broken"
        lab.ways["db"].mend()
        normal = wait_until("bookings work again", lambda: crowd.done > before, BACK_TO_NORMAL)
        wait_until("nobody still waits", lambda: crowd.done >= before + 4, BACK_TO_NORMAL)
    assert crowd.gave_up == []
    assert max(ready_took) < 2 + SLACK, ready_took
    print(f"slowest answer {crowd.slowest:.1f} s, /ready {max(ready_took):.1f} s, "
          f"normal after {normal:.1f} s, answers {sorted(crowd.answers)}")  # fmt: skip
    return crowd, normal


def test_frozen_for_a_minute(lab: Lab) -> None:
    crowd, _ = broken_for_a_minute(lab, lab.ways["db"].freeze)
    assert crowd.slowest < REQUEST_LIMIT + SLACK
    assert crowd.answers <= {201, 503, 504}


def test_gone_for_a_minute(lab: Lab) -> None:
    crowd, _ = broken_for_a_minute(lab, lab.ways["db"].cut)
    assert crowd.slowest < REQUEST_LIMIT + SLACK
    assert crowd.answers <= {201, 503}


def test_slow(lab: Lab) -> None:
    """A second for each question: too slow for a booking, which asks many."""
    lab.ways["db"].slow(2000)
    trip = lab.trip()
    started = time.monotonic()
    answer = lab.book(trip)
    assert time.monotonic() - started < REQUEST_LIMIT + SLACK
    # A new connection needs many questions, and is given up after 10 seconds.
    code = answer.json()["error"]["code"]
    assert (answer.status_code, code) in ((504, "TIMEOUT"), (503, "DB_UNAVAILABLE"))
    lab.ways["db"].mend()
    wait_until("the booking works", lambda: lab.book(trip).status_code == 201, BACK_TO_NORMAL)


def lost_while_saving(lab: Lab, lose: Callable[[], object]) -> bool:
    """Whether the first try had saved the booking. The visitor never learns it, and tries again."""
    trip = lab.trip()
    with ThreadPoolExecutor() as pool, lab.held("bookings"):
        first = pool.submit(lab.book, trip)
        lab.wait_for_hold()
        lose()
        answer = first.result()
        assert answer.status_code in (503, 504), answer.text
        lab.ways["db"].mend()
        lab.wait_for_no_hold()
    saved = lab.sql(f"SELECT count(*) FROM bookings WHERE idempotency_key = '{trip.key}'") == "1"
    wait_until("the booking works", lambda: lab.book(trip).status_code == 201, BACK_TO_NORMAL)
    return saved


def test_connection_lost_while_saving(lab: Lab) -> None:
    assert lost_while_saving(lab, lab.ways["db"].cut), "the database was already saving it"


def test_frozen_while_saving(lab: Lab) -> None:
    assert lost_while_saving(lab, lab.ways["db"].freeze), "the database was already saving it"


def test_gone_after_an_email_was_sent(lab: Lab) -> None:
    """It was sent, and saving that failed. After its lease it is sent once more."""
    sent = lab.asked("email")
    with lab.held("notification_attempts", saving=False, seconds=3):
        lab.booked()
        lab.wait_for_hold()
        lab.ways["db"].cut()
        lab.wait_for_no_hold()
    assert lab.asked("email") == sent + 1
    lab.ways["db"].mend()
    lab.later(hours=1)
    lab.tick()
    wait_until("it was sent again", lambda: lab.asked("email") == sent + 2)


def test_the_database_drops_the_save(lab: Lab) -> None:
    drop = """SELECT pg_terminate_backend(pid) FROM pg_stat_activity
        WHERE wait_event = 'PgSleep'"""
    assert not lost_while_saving(lab, lambda: lab.sql(drop)), "it should have been undone"


def test_tried_again_while_the_first_try_is_still_saving(lab: Lab) -> None:
    trip = lab.trip()
    with ThreadPoolExecutor() as pool, lab.held("bookings", seconds=3):
        first = pool.submit(lab.book, trip)
        lab.wait_for_hold()
        answers = [pool.submit(lab.book, trip) for _ in range(3)]
        assert {a.result().status_code for a in [first, *answers]} <= {201, 409}
        assert first.result().status_code == 201
    assert lab.book(trip).status_code == 201  # `book` checks that it is the same booking


def test_frozen_while_an_answer_is_kept(lab: Lab) -> None:
    """The gateway keeps the answer of some requests under their Idempotency-Key. Tidying that up
    needs the database too, and must not make the visitor wait longer."""
    trip, booking = lab.booked()
    lab.sql(f"""UPDATE bookings SET status = 'completed', completed_at = now(),
        completed_by = 'provider' WHERE id = '{booking}'""")

    def review(key: str) -> httpx.Response:
        return lab.ask(
            "POST", f"/bookings/{booking}/reviews", trip.token,
            json={"rating": 5, "comment": "Good"}, headers={"Idempotency-Key": key},
        )  # fmt: skip

    key = str(uuid.uuid4())
    with ThreadPoolExecutor() as pool, lab.held("reviews", saving=False):
        started = time.monotonic()
        first = pool.submit(review, key)
        lab.wait_for_hold()
        lab.ways["db"].freeze()
        answer = first.result()
        took = time.monotonic() - started
        lab.ways["db"].mend()
        lab.wait_for_no_hold()
    assert answer.status_code == 504, answer.text
    assert took < REQUEST_LIMIT + SLACK, took
    wait_until("the review works", lambda: review(key).status_code == 201, BACK_TO_NORMAL)
    assert lab.sql(f"SELECT count(*) FROM reviews WHERE booking_id = '{booking}'") == "1"


def test_the_database_works_but_too_slowly(lab: Lab) -> None:
    """Postgres itself stops a statement one second before the request's time is up."""
    trip = lab.trip()
    with lab.held("bookings", saving=False, seconds=20):
        started = time.monotonic()
        answer = lab.book(trip)
        assert time.monotonic() - started < REQUEST_LIMIT + SLACK
        assert (answer.status_code, answer.json()["error"]["code"]) == (504, "TIMEOUT")
    assert lab.book(trip).status_code == 201
