"""Write the JSON Schema of each event and of an audit entry to docs/events/, and what the
analytics service counts to docs/analytics/catalog.json. CI uses --check."""

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # allow `python scripts/x.py`

import json
import sys
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.analytics_config import ANALYTICS
from app.contracts.audit import AuditEntry
from app.contracts.events import EVENT_TYPES, Envelope

OUTPUT_DIR = Path(__file__).resolve().parents[2] / "docs" / "events"
CATALOG_PATH = OUTPUT_DIR.parent / "analytics" / "catalog.json"


def models() -> dict[str, type[BaseModel]]:
    return {"Envelope": Envelope, "AuditEntry": AuditEntry, **EVENT_TYPES}


def render(name: str) -> str:
    schema: dict[str, Any] = models()[name].model_json_schema(mode="serialization")
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def catalog() -> str:
    """Every analytics event with its properties. The website's tests compare theirs with it."""
    events = {
        spec.name: {
            "source": spec.source,
            "subject": spec.subject,
            "props": spec.props.model_json_schema(mode="validation"),
        }
        for spec in ANALYTICS.events
    }
    return json.dumps({"events": events}, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def path_for(name: str) -> Path:
    return OUTPUT_DIR / f"{name}.schema.json"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if "--check" in args:
        stale = [
            name
            for name in models()
            if not path_for(name).exists()
            or path_for(name).read_text(encoding="utf-8") != render(name)
        ]
        if not CATALOG_PATH.exists() or CATALOG_PATH.read_text(encoding="utf-8") != catalog():
            stale.append("the analytics catalog")
        if stale:
            print(f"Out of date: {', '.join(stale)}. Run: uv run python scripts/export_events.py")
            return 1
        return 0
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    for name in models():
        path_for(name).write_text(render(name), encoding="utf-8", newline="\n")
    CATALOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CATALOG_PATH.write_text(catalog(), encoding="utf-8", newline="\n")
    print(f"Wrote {len(models())} schemas to {OUTPUT_DIR} and {CATALOG_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
