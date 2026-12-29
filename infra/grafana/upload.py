"""Bring the dashboard and the alerts of this folder to Grafana. Repeat it as often as you like.

    GRAFANA_URL=https://<name>.grafana.net GRAFANA_TOKEN=... python infra/grafana/upload.py

The token belongs to a service account with the role Editor (docs/runbooks/monitoring.md). Only the
standard library, so that it runs anywhere."""

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
FOLDER = "tour-packages"
METRICS = os.environ.get("GRAFANA_METRICS_UID", "grafanacloud-prom")


class Refused(Exception):
    def __init__(self, status: int, text: str) -> None:
        super().__init__(f"Grafana answered {status}: {text[:500]}")
        self.status = status


def call(method: str, path: str, body: bytes, kind: str, **headers: str) -> None:
    base = os.environ["GRAFANA_URL"].rstrip("/")
    if not base.startswith(("https://", "http://localhost", "http://127.0.0.1")):
        raise SystemExit("GRAFANA_URL must start with https://")
    request = urllib.request.Request(
        base + path,
        data=body,
        method=method,
        headers={
            "Authorization": f"Bearer {os.environ['GRAFANA_TOKEN']}",
            "Content-Type": kind,
            **headers,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            if answer.geturl() != request.full_url:  # such as to a page to sign in
                raise SystemExit(f"Grafana sent us on to {answer.geturl()}. Is GRAFANA_URL right?")
    except urllib.error.HTTPError as exc:
        raise Refused(exc.code, exc.read().decode(errors="replace")) from None


def main() -> None:
    folder = {"uid": FOLDER, "title": "Tour packages"}
    try:
        call("POST", "/api/folders", json.dumps(folder).encode(), "application/json")
    except Refused as exc:
        if exc.status not in (409, 412):  # it is there already
            raise
    dashboard = json.loads((HERE / "dashboard.json").read_text(encoding="utf-8"))
    body = {"dashboard": dashboard, "folderUid": FOLDER, "overwrite": True}
    call("POST", "/api/dashboards/db", json.dumps(body).encode(), "application/json")
    print("The dashboard is up to date.")
    # Prometheus' file has its groups under "groups:", and this address wants them under the name
    # they get in Grafana.
    rules = (HERE / "alerts.yml").read_text(encoding="utf-8")
    if rules.count("\ngroups:\n") != 1:
        raise SystemExit("alerts.yml must have one line 'groups:'")
    call(
        "POST",
        "/api/convert/prometheus/config/v1/rules",
        rules.replace("\ngroups:\n", "\nalerts:\n").encode(),
        "application/yaml",
        **{
            "X-Grafana-Alerting-Datasource-UID": METRICS,
            "X-Grafana-Alerting-Folder-UID": FOLDER,
        },
    )
    print("The alerts are up to date.")


if __name__ == "__main__":
    if missing := [n for n in ("GRAFANA_URL", "GRAFANA_TOKEN") if not os.environ.get(n)]:
        sys.exit(f"Set {' and '.join(missing)} first.")
    try:
        main()
    except (Refused, urllib.error.URLError) as exc:
        sys.exit(str(exc))
