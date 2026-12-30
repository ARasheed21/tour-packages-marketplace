"""The numbers of the load tests (infra/load/results.py), which decide what we say about them."""

import importlib.util
import sys
from pathlib import Path

import pytest

_FILE = Path(__file__).resolve().parents[3] / "infra" / "load" / "results.py"
_SPEC = importlib.util.spec_from_file_location("load_results", _FILE)
assert _SPEC and _SPEC.loader
results = importlib.util.module_from_spec(_SPEC)
sys.modules["load_results"] = results
_SPEC.loader.exec_module(results)

Request = results.Request


def _requests(count, status=200, seconds=0.1, kind="tour_list", start=0.0, every=0.02):
    return [Request(start + i * every, seconds, status, kind) for i in range(count)]


def test_the_percentile_is_a_time_that_was_measured():
    assert results.percentile([3.0, 1.0, 2.0], 95) == 3.0
    assert results.percentile([1.0] * 95 + [9.0] * 5, 95) == 1.0
    assert results.percentile([1.0] * 94 + [9.0] * 6, 95) == 9.0
    assert results.percentile([7.0], 50) == 7.0


def test_there_is_no_percentile_of_nothing():
    with pytest.raises(ValueError):
        results.percentile([], 95)


def test_a_step_within_the_targets():
    step = results.measure(_requests(1000), rate=50, seconds=20)
    assert step.meets_targets
    assert step.good_per_second == pytest.approx(50, rel=0.01)
    assert step.on_time == 1
    assert step.p95 == 0.1


def test_fast_refusals_do_not_make_a_step_look_fast():
    step = results.measure(
        _requests(100, seconds=0.4) + _requests(900, status=503, seconds=0.001), rate=50, seconds=20
    )
    assert step.p95 == 0.4
    assert step.good_per_second == 5  # a second, of the 20
    assert step.refused == 0.9
    assert not step.meets_targets


def test_a_step_where_everything_was_refused():
    step = results.measure(_requests(1000, status=503), rate=50, seconds=20)
    assert step.p95 is None
    assert step.good_per_second == 0
    assert not step.meets_targets


def test_a_step_in_which_the_api_was_gone():
    step = results.measure([], rate=50, seconds=20)
    assert not step.meets_targets
    # No answer at all, which is not a refusal.
    assert results.measure(_requests(1000, status=0), rate=50, seconds=20).broken == 1


def test_a_run_that_ended_early_does_not_meet_the_targets():
    step = results.measure(_requests(500), rate=50, seconds=20)
    assert step.on_time == 0.5
    assert not step.meets_targets


def test_slow_tour_pages_cannot_hide_behind_fast_lists():
    pages = _requests(60, seconds=2, kind="tour_page") + _requests(140, kind="tour_page")
    step = results.measure(_requests(800) + pages, rate=50, seconds=20)
    assert step.p95 == 2
    assert not step.meets_targets


def test_an_answer_after_the_end_of_a_step_does_not_count_for_its_speed():
    # Sent within 20 seconds, but the server needed 40 for them.
    late = [Request(i / 50, i / 50 + 0.1, 200, "tour_list") for i in range(1000)]
    assert results.measure(late, rate=50, seconds=20).good_per_second == pytest.approx(25, rel=0.02)


def test_a_limit_of_requests_is_not_a_good_answer():
    step = results.measure(_requests(900) + _requests(100, status=429), rate=50, seconds=20)
    assert step.unexpected == 0.1
    assert not step.meets_targets


def test_a_booking_that_somebody_else_got_first_is_a_good_answer():
    step = results.measure(
        _requests(980) + _requests(20, status=409, kind="book"), rate=50, seconds=20
    )
    assert step.meets_targets
    # But not for a page.
    assert not results.measure(_requests(1000, status=409), rate=50, seconds=20).meets_targets


def test_only_the_pages_with_a_target_count_for_the_time():
    slow_sign_in = _requests(100, seconds=2, kind="sign_in")
    assert results.measure(_requests(900) + slow_sign_in, rate=50, seconds=20).meets_targets


def _step(rate, ok, good=None):
    count = (good if good is not None else rate) * 20
    refused = _requests(rate * 20 - count, status=503)
    some = _requests(count, seconds=0.01 if ok else 0.6, every=19 / count)
    return results.measure(some + refused, rate=rate, seconds=20)


def test_the_limit_is_the_last_rate_before_the_first_failure():
    assert results.limit_of([_step(25, True), _step(50, True), _step(75, False)]) == 50
    # A lucky step after a failed one doesn't count.
    assert results.limit_of([_step(25, True), _step(50, False), _step(75, True)]) == 25
    assert results.limit_of([_step(25, False)]) == 0
    assert results.limit_of([]) == 0


def test_whether_it_collapses_past_the_limit():
    assert results.kept(
        [_step(50, True), _step(100, False, 80), _step(200, False, 60)]
    ) == pytest.approx(0.75, rel=0.01)
    assert results.kept([]) == 0


def test_the_time_until_it_is_normal_again():
    # A peak ends at 10. Slow until 14, then good.
    requests = [Request(t / 10, 2.0 if t < 140 else 0.1, 200, "tour_page") for t in range(100, 300)]
    assert results.recovery(requests, end_of_peak=10, until=30) == 4


def test_a_good_second_between_bad_ones_is_not_normal():
    requests = [
        Request(t / 10, 0.1 if 120 <= t < 130 or t >= 160 else 2.0, 200, "tour_page")
        for t in range(100, 300)
    ]
    assert results.recovery(requests, end_of_peak=10, until=30) == 6


def test_a_second_in_which_nobody_asked_for_a_page_is_no_bad_one():
    requests = [Request(t / 10, 0.1, 200, "tour_page") for t in range(100, 300)]
    requests[20:30] = [Request(12.5, 0.1, 200, "catalog")]
    assert results.recovery(requests, end_of_peak=10, until=30) == 0


def test_it_never_is_normal_again():
    bad = [Request(t / 10, 0.1, 503, "tour_page") for t in range(100, 300)]
    assert results.recovery(bad, end_of_peak=10, until=30) is None
    # Nobody answers any more: silence isn't normal either.
    assert results.recovery([], end_of_peak=10, until=30) is None


def test_growth_compares_the_middle_with_the_end():
    # What the start needs, such as filling the pool, isn't a leak.
    assert results.growth([50, 80, 100, 100, 100, 100, 100, 100, 100]) == 0
    assert results.growth([100, 100, 100, 100, 100, 100, 120, 120, 120]) == pytest.approx(0.2)
    assert results.growth([200, 200, 100, 100, 100, 100, 50, 50, 50]) < 0
    with pytest.raises(ValueError):
        results.growth([1, 2])


def test_a_small_difference_is_none():
    assert results.compare(100, 109) == "no difference"
    assert results.compare(100, 111) == "higher"
    assert results.compare(100, 89) == "lower"
    assert results.compare(0, 0) == "no difference"
    assert results.compare(0, 50) == "higher"


def test_a_limit_changed_only_if_every_run_says_so():
    assert results.compare_limits([15, 20, 15], [30, 25, 30]) == "higher"
    assert results.compare_limits([15, 20, 15], [30, 20, 30]) == "no clear difference"
    assert results.compare_limits([30, 25], [15, 20]) == "lower"


def test_the_median_of_three_runs():
    assert results.median([100, 300, 110]) == 110
    # One of the runs has no answer: that is the worst there is, not a gap.
    assert results.median([0.1, None, 0.2]) == 0.2
    assert results.median([0.1, None, None]) is None


def test_reading_the_file_of_k6(tmp_path):
    path = tmp_path / "k6.csv"
    path.write_text(
        "metric_name,timestamp,metric_value,error_code,name,scenario,status\n"
        "http_req_duration,1700000001500,500.0,,tour_list,r50,200\n"
        "http_req_waiting,1700000001500,400.0,,tour_list,r50,200\n"
        "http_req_duration,1700000002000,3000.0,1050,book,r50,0\n"
        "dropped_iterations,1700000003000,2,,,r50,\n"
        "waited,1700000003000,1234.0,,,people,\n"
    )
    run = results.read(path)
    assert run.requests == {
        "r50": [
            # From when it was sent, not from when it was answered.
            Request(1700000001.0, 0.5, 200, "tour_list"),
            Request(1699999999.0, 3.0, 0, "book"),
        ]
    }
    assert run.waited == [1.234]
