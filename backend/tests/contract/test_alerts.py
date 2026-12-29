"""The alerts and the dashboard of Grafana are files of ours. A measurement that is renamed here
would make an alert silent, and nobody would notice."""

import re
from pathlib import Path

import pytest
from prometheus_client import generate_latest

from app.core.metrics import Metrics

ROOT = Path(__file__).resolve().parents[3]
GRAFANA = ROOT / "infra" / "grafana"
RUNBOOK = ROOT / "docs" / "runbooks" / "alerts.md"
ALERTS = (GRAFANA / "alerts.yml").read_text(encoding="utf-8")
# Prometheus' own, and those of Grafana's check from outside.
NOT_OURS = {"probe_success", "ALERTS"}
_NAME = re.compile(
    r"\b[a-z]+(?:_[a-z0-9]+)*_(?:total|seconds|bucket|count|bytes|connections|depth|info|success)\b"
)


def measured() -> set[str]:
    text = generate_latest(Metrics().registry).decode()
    names = set()
    for name, kind in re.findall(r"^# TYPE (\S+) (\S+)$", text, re.MULTILINE):
        names.add(name)
        if kind == "histogram":
            names |= {f"{name}_bucket", f"{name}_count", f"{name}_sum"}
    return names


@pytest.mark.parametrize("file", ["alerts.yml", "alerts.test.yml", "dashboard.json"])
def test_every_measurement_exists(file: str) -> None:
    used = set(_NAME.findall((GRAFANA / file).read_text(encoding="utf-8")))
    assert len(used) >= 5
    assert used - measured() - NOT_OURS == set()


def test_every_alert_says_what_to_do() -> None:
    names = re.findall(r"^ +- alert: (\w+)$", ALERTS, re.MULTILINE)
    links = re.findall(r"^ +runbook_url: \S+/docs/runbooks/alerts\.md#(\w+)$", ALERTS, re.MULTILINE)
    headings = re.findall(r"^## (\w+)$", RUNBOOK.read_text(encoding="utf-8"), re.MULTILINE)
    assert names == headings
    assert links == [name.lower() for name in names]


def test_a_counter_that_an_alert_reads_is_there_from_the_start() -> None:
    """increase() misses the first count of a series that wasn't there before."""
    text = generate_latest(Metrics().registry).decode()
    for counter in set(re.findall(r"increase\((\w+_total)", ALERTS)):
        assert re.search(rf"^{counter}{{\S+}} 0\.0$", text, re.MULTILINE), counter
