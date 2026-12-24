"""The tick's job runner (spec D§11)."""

from app.core.jobs import FAILED, Job, item_failed, run_jobs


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

    run = await run_jobs([Job("one", one), Job("boom", boom), Job("worker", parts)])
    assert order == ["one", "boom", "parts"]
    assert run.done == {"one": 2, "boom": FAILED, "events": 3, "deliveries": 4}
    assert (run.failed_items, run.skipped) == ({}, [])
    [problem] = run.problems()
    assert (problem.name, problem.after) == ("boom", 1)


async def test_a_job_gets_the_time_left_and_none_runs_after_the_budget() -> None:
    now = [0.0]
    seen: list[float] = []

    async def slow(left: float) -> int:
        seen.append(left)
        now[0] += 30
        return 1

    run = await run_jobs([Job("a", slow), Job("b", slow)], 25, clock=lambda: now[0])
    assert seen == [25] and run.done == {"a": 1}
    assert run.skipped == ["b"]
    [problem] = run.problems()
    assert (problem.name, problem.after) == ("b:skipped", 3)  # once can happen


async def test_items_that_failed_are_told_apart_from_nothing_to_do() -> None:
    async def some(_: float) -> int:
        for _ in range(3):
            item_failed()
        return 0

    async def nothing(_: float) -> int:
        return 0

    run = await run_jobs([Job("some", some), Job("nothing", nothing)])
    assert run.done == {"some": 0, "nothing": 0}
    assert run.failed_items == {"some": 3}
    [problem] = run.problems()
    assert problem.name == "some:items" and "3 items" in problem.text
    item_failed()  # outside a run it does nothing
