"""Two copies of the API behind a balancer that chooses at random. What one copy promises has to
hold for both together, also when one of them is killed. Needs LAB_COPIES=2."""

import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from lab import COPIES, Crowd, Lab, unanswered, wait_until

pytestmark = pytest.mark.skipif(len(COPIES) != 2, reason="LAB_COPIES=2 is not set")

BLOCKED_AFTER = 20  # refused sign-ins of one address in an hour
BLOCK_IS_KNOWN = 60.0  # seconds: how long a copy keeps its list of blocked addresses


def on_both[T](do: Callable[[str], T]) -> list[T]:
    """The same on both copies, at the same moment."""
    with ThreadPoolExecutor() as pool:
        return list(pool.map(do, COPIES))


def sign_in(lab: Lab, address: str, email: str, copy: str | None = None) -> httpx.Response:
    return lab.ask(
        "POST", "/auth/login", copy=copy,
        json={"email": email, "password": "not-the-password"},
        headers={"X-Visitor-IP": address},
    )  # fmt: skip


def early_in_a_minute(lab: Lab, seconds: float) -> None:
    """Shared limits count by the minute of the clock, and a new one would start them again."""
    left = 60 - float(lab.sql("SELECT extract(second FROM now())"))
    if left < seconds:
        time.sleep(left + 0.1)


def test_guessing_a_password_is_no_easier(lab: Lab) -> None:
    early_in_a_minute(lab, 15)
    tries = [sign_in(lab, "203.0.113.5", "mona@example.com", COPIES[i % 2]) for i in range(12)]
    assert Counter(t.status_code for t in tries) == {401: 5, 429: 7}


def test_an_address_that_goes_on_is_blocked_once_and_everywhere(lab: Lab) -> None:
    early_in_a_minute(lab, 30)
    address = "203.0.113.6"
    for number in range(5 + BLOCKED_AFTER):
        answer = sign_in(lab, address, "omar@example.com", COPIES[number % 2])
        assert answer.status_code == (401 if number < 5 else 429), answer.text
    blocks = f"SELECT count(*) FROM gateway_blocks WHERE network >>= '{address}'"
    assert lab.sql(blocks) == "1"

    def blocked(copy: str) -> bool:
        answer = lab.ask("GET", "/categories", copy=copy, headers={"X-Visitor-IP": address})
        return answer.status_code == 403

    took = [
        wait_until(f"{copy} knows", lambda copy=copy: blocked(copy), BLOCK_IS_KNOWN + 5)
        for copy in COPIES
    ]
    print(f"blocked by both after {max(took):.0f} s")


def test_the_team_hears_of_a_problem_once(lab: Lab) -> None:
    lab.kill()  # they forget what they told before
    lab.sql("DELETE FROM rate_limit_counters")
    lab.start_api()

    def told() -> int:
        return sum(email["to"] == "team@example.com" for email in lab.record()["emails"])

    before = told()
    lab.sql("ALTER TABLE categories RENAME TO not_there")
    try:
        answers = on_both(lambda copy: lab.ask("GET", "/categories", copy=copy).status_code)
    finally:
        lab.sql("ALTER TABLE not_there RENAME TO categories")
    assert answers == [500, 500]
    wait_until("the team was told", lambda: told() > before)
    time.sleep(3)
    assert told() == before + 1


def test_one_key_on_both_copies_is_one_booking(lab: Lab) -> None:
    """A visitor whose first try hangs tries again, and reaches the other copy."""
    for _ in range(5):
        trip = lab.trip()
        answers = on_both(lambda copy, trip=trip: lab.book(trip, copy).status_code)
        assert 201 in answers and set(answers) <= {201, 409}, answers
        assert lab.book(trip).status_code == 201  # `book` checks that it is the same one


def test_the_jobs_run_on_both_at_once(lab: Lab) -> None:
    """Each thing that is due is done by one of them. `check` compares the money and the emails."""
    count = 6
    unanswered = [lab.booked()[1] for _ in range(count)]
    for _ in range(count):
        trip, booking = lab.accepted()
        assert lab.open_page(trip, booking).status_code == 200
        lab.overdue(booking)
    paid = [lab.paid() for _ in range(count)]
    wait_until("all work is done", lab.settled)
    refunds = lab.asked("refund")
    lab.ways["paymob"].cut()  # so that the refunds wait for the jobs
    for trip, booking in paid:
        assert lab.ask("POST", f"/bookings/{booking}/cancel", trip.token).status_code == 200
    cancelled = [booking for _, booking in paid]
    tried = "r.problem IS NOT NULL"
    wait_until("each refund was tried", lambda: refunds_where(lab, cancelled, tried) == count)
    lab.ways["paymob"].mend()
    lab.kill()  # or their circuit breakers would keep them from asking for half a minute
    lab.start_api()
    lab.later(hours=1)
    lab.sql(f"""UPDATE bookings SET created_at = created_at - interval '3 days'
                WHERE id IN ({quoted(unanswered)})""")

    lab.sql("DELETE FROM rate_limit_counters")
    early_in_a_minute(lab, 10)
    ran = on_both(lambda copy: lab.tick(copy, wait=False))  # or they wouldn't run together

    done = Counter[str]()
    for each in ran:
        failed_jobs = [name for name, did in each["jobs"].items() if did == -1]
        assert (failed_jobs, each["failed_items"], each["skipped"]) == ([], {}, [])
        done.update(each["jobs"])
    assert done["expire_bookings"] == count, ran
    assert done["payment_timeouts"] == count, ran
    wait_until("the refunds are done", lambda: refunds_done(lab, cancelled) == count)
    assert lab.asked("refund") - refunds == count
    print("done by each copy:", [{k: v for k, v in r["jobs"].items() if v} for r in ran])


def quoted(ids: list[str]) -> str:
    return ", ".join(f"'{id_}'" for id_ in ids)


def refunds_where(lab: Lab, bookings: list[str], what: str) -> int:
    return int(
        lab.sql(f"""SELECT count(*) FROM payment_refunds r JOIN payments p ON p.id = r.payment_id
            WHERE p.reference_id IN ({quoted(bookings)}) AND {what}""")
    )


def refunds_done(lab: Lab, bookings: list[str]) -> int:
    return refunds_where(lab, bookings, "r.status = 'done'")


def test_one_is_killed_while_a_booking_is_saved(lab: Lab) -> None:
    """The visitor got no answer and tries again. The other copy knows the booking, and does the
    work that the dead one left behind."""
    dead, alive = COPIES
    trip = lab.trip()
    with ThreadPoolExecutor() as pool, lab.held("bookings", seconds=3):
        first = pool.submit(lab.book, trip, dead)
        lab.wait_for_hold()
        lab.kill(dead)
        assert unanswered(first)
        lab.wait_for_no_hold()
    assert lab.book(trip).status_code == 201
    left = f"""SELECT count(*) FROM event_outbox
               WHERE status = 'pending' AND payload::text LIKE '%{lab.told[trip.key]}%'"""
    lab.tick(alive)
    wait_until("its event is done", lambda: lab.sql(left) == "0")


@pytest.mark.parametrize('n', range(6))
def test_one_is_killed_under_load(lab: Lab, n: int) -> None:
    dead = COPIES[1]
    with Crowd(lab, people=12) as crowd:
        wait_until("bookings work", lambda: crowd.done >= 12)
        with lab.held("bookings", seconds=4):  # so that it has some in its hands
            lab.wait_for_hold()
            time.sleep(1)
            crowd.tries.clear()
            lab.kill(dead)
        killed, before = time.monotonic(), crowd.done
        longest, last = 0.0, killed
        while time.monotonic() - killed < 20:
            if crowd.done > before:
                now = time.monotonic()
                longest, last, before = max(longest, now - last), now, crowd.done
            elif time.monotonic() - last > 3 and not getattr(crowd, "told", False):
                crowd.told = True
                print("STUCK", [(t.status, round(t.seconds, 1)) for t in crowd.tries[-15:]])
                print(lab.sql("""SELECT pid, client_addr, state, wait_event_type, wait_event,
                  round(extract(epoch from now()-xact_start)), pg_blocking_pids(pid), left(query, 90)
                  FROM pg_stat_activity WHERE state <> 'idle' OR wait_event_type = 'Lock'"""))
            time.sleep(0.05)
        without = crowd.done
        lab.start_api()
        wait_until("bookings go on", lambda: crowd.done >= without + 12)
    lost = [t for t in crowd.tries if t.status != 201]
    print(f"{len(lost)} of {len(crowd.tries)} tries got no booking, the longest time without one "
          f"was {longest:.1f} s, the slowest answer {crowd.slowest:.1f} s")  # fmt: skip
    print(Counter((t.status, round(t.seconds)) for t in crowd.tries))
    from lab import compose
    log = compose("logs","--no-log-prefix","--since","45s","balancer").stdout.splitlines()
    print("\n".join("NGX "+l[:330] for l in log if "[error]" in l or '" 50' in l))
    assert crowd.gave_up == []
    assert crowd.answers <= {201, 502}
    assert lost, "nothing was in its hands, so this proves nothing"
    assert longest < 5, f"for {longest:.1f} s no booking worked"


def test_the_connections_to_the_database(lab: Lab) -> None:
    """docs/runbooks/copies.md adds them up: 18 for each copy."""
    most = 0
    with Crowd(lab, people=60) as crowd:
        for _ in range(20):
            held = "SELECT count(*) FROM pg_stat_activity WHERE client_addr IS NOT NULL"
            most = max(most, int(lab.sql(held)))
            time.sleep(0.25)
    assert crowd.answers <= {201}, crowd.answers
    assert 18 < most <= 18 * len(COPIES), most  # more than one copy could have
    assert lab.sql("SELECT count(*) > 0 FROM rate_limit_counters") == "t"
    print(f"at most {most} connections")
