"""The tick's job runner (spec D§11)."""

from app.core.jobs import FAILED, Job, run_jobs


async def test_jobs_run_in_order_and_a_failure_stops_nothing() -> None:
    order: list[str] = []

    async def one(_: float) -> int:
        order.append("one")
        return 2

    async def boom(_: float) -> int:
        order.append("boom")
        raise RuntimeError("database asleep")

    async def parts(_: float) -> dict[str, int]:
        order.append("parts")
        return {"events": 3, "deliveries": 4}

    done = await run_jobs([Job("one", one), Job("boom", boom), Job("worker", parts)])
    assert order == ["one", "boom", "parts"]
    assert done == {"one": 2, "boom": FAILED, "events": 3, "deliveries": 4}


async def test_a_job_gets_the_time_left_and_none_runs_after_the_budget() -> None:
    now = [0.0]
    seen: list[float] = []

    async def slow(left: float) -> int:
        seen.append(left)
        now[0] += 30
        return 1

    done = await run_jobs([Job("a", slow), Job("b", slow)], 25, clock=lambda: now[0])
    assert seen == [25] and done == {"a": 1}
