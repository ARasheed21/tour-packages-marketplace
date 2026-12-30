"""The report of the load tests (infra/load/report.py): the right number in the right place."""

import importlib.util
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest

_FOLDER = Path(__file__).resolve().parents[3] / "infra" / "load"
MACHINE = {"cpu": "Some CPU", "cpus": 4, "commit": "abc1234", "delay_ms": 8}
BASIS = {"machine": MACHINE, "k6_cpu": 61.0}
PLACES = {"sold": 10, "refused": 190, "unanswered": 0, "waited_p50": 1.2, "waited_max": 3.4}


@pytest.fixture
def report(monkeypatch):
    monkeypatch.syspath_prepend(str(_FOLDER))
    spec = importlib.util.spec_from_file_location("load_report", _FOLDER / "report.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    yield module
    sys.modules.pop("results", None)


def _step(rate, p95=0.2, good=None, meets=True):
    return {
        "rate": rate, "sent": rate * 25, "good_per_second": rate if good is None else good,
        "p50": p95 and p95 / 2, "p95": p95, "refused": 0.0, "broken": 0.0, "unexpected": 0.0,
        "on_time": 1.0, "meets_targets": meets,
    }  # fmt: skip


def _load(step):
    return {"step": step, "api_cpu": 90.0, "db_cpu": None, "connections": 7.0}


def _image(limit, p95):
    slow = [_load(_step(40, None, 0.0, False)), _load(_step(60, 9.0, 20.0, False))]
    runs = [[_load(_step(r, p95, meets=r <= limit)) for r in (10, 20, 30)] + slow] * 3
    return {
        "steps": runs, "mixed": [_step(20, p95)] * 3, "last_places": [PLACES] * 3,
        "spike": [4, None, 6],
    }  # fmt: skip


def test_the_full_report_compares_old_and_new(report):
    found = {**BASIS, "rate": 20, "old": _image(10, 0.4), "new": _image(30, 0.2)}
    text, graph = report.write("full", found)
    assert "Before: within the targets up to **10 requests a second**" in text
    assert "After: within the targets up to **30 requests a second**" in text
    assert "The limit: higher." in text
    assert "400 ms before, 200 ms after (lower)" in text
    assert "normal again after 6 s" in text
    assert "| 40 a second | 0.0 | none | 0.0% |" in text  # nobody got a page
    root = ElementTree.fromstring(graph)
    assert len(root.findall("{*}polyline")) == 4
    for line in root.findall("{*}polyline"):
        assert all(0 <= float(p.split(",")[0]) <= 760 for p in line.get("points").split())


def test_the_full_report_of_one_version(report):
    text, graph = report.write("full", {**BASIS, "rate": 20, "new": _image(30, 0.2)})
    assert "This version: within the targets up to **30 requests a second**" in text
    assert "Before" not in text + graph


def test_the_short_report_and_the_long_one(report):
    found = {**BASIS, "rate": 20, "mixed": _step(20), "last_places": PLACES}
    text, graph = report.write("short", found)
    assert "1 of 1 runs" in text and "10 sold, 0 people without an answer" in text
    assert graph is None
    soak = {"step": _step(20), "growth": 0.021, "memory": [150.0, 152.0, 155.0]}
    text, _ = report.write("soak", {**BASIS, "rate": 20, "soak": soak})
    assert "150 MB in the first minute, 155 MB in the last one" in text and "+2.1%" in text


def test_a_report_says_what_did_not_pass(report):
    good = {**BASIS, "rate": 20, "old": _image(10, 0.4), "new": _image(30, 0.2)}
    assert report.failures("full", good) == [
        "Far above the limit less than 70% of the good answers are left."
    ]
    good["new"]["steps"] = [[_load(_step(30)), _load(_step(60, good=25, meets=False))]] * 3
    assert report.failures("full", good) == []
    assert "**Passed.**" in report.write("full", good)[0]
    # What only the old code does wrong is no failure of the new one.
    good["old"]["mixed"] = [_step(20, 3.0, meets=False)] * 3
    assert report.failures("full", good) == []
    good["new"].update(
        mixed=[_step(20), _step(20, meets=False), _step(20, meets=False)],
        last_places=[PLACES, {**PLACES, "sold": 11}, PLACES],
        spike=[None, 4, None],
    )
    assert len(report.failures("full", good)) == 3
    limited = {**_step(20, meets=False), "unexpected": 0.08}
    text, _ = report.write("short", {**BASIS, "rate": 20, "mixed": limited, "last_places": PLACES})
    assert "**Not passed:** The targets were missed at 20 requests a second." in text
    assert "8.0%" in text


def test_the_report_of_one_copy_and_two(report):
    counting = {"ms": 18.4, "per_second": 160.0, "db_ms": 0.21}
    found = {
        **BASIS, "rate": 20, "one": _image(20, 0.4), "two": _image(30, 0.2), "counting": counting,
    }  # fmt: skip
    text, graph = report.write("copies", found)
    assert "One copy: within the targets up to **20 requests a second**" in text
    assert "Two copies: within the targets up to **30 requests a second**" in text
    assert "400 ms one copy, 200 ms two copies" in text
    assert "7 of 15" in text and "7 of 30" in text
    assert "0.21 ms" in text and "copies.svg" in text
    assert "Two copies" in graph
    kept = {**found["two"], "steps": [run[:3] for run in found["two"]["steps"]]}
    assert report.failures("copies", {**found, "two": kept}) == []
    unfair = {**kept, "last_places": [{**PLACES, "sold": 11}] * 3}
    assert len(report.failures("copies", {**found, "two": unfair})) == 1
