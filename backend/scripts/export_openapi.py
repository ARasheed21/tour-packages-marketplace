"""Write the API contract to docs/openapi.json. Use --check in CI to fail on drift."""

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # allow `python scripts/x.py`

import json
import os
import sys
from pathlib import Path
from typing import Any

OUTPUT = Path(__file__).resolve().parents[2] / "docs" / "openapi.json"


def build_openapi() -> dict[str, Any]:
    # The contract doesn't depend on runtime config; placeholders let this run anywhere.
    os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://placeholder@localhost/none")
    os.environ.setdefault("JWT_SECRET", "placeholder-secret-for-openapi-export-only!")
    from app.main import create_app

    return create_app().openapi()


def render(spec: dict[str, Any]) -> str:
    return json.dumps(spec, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    content = render(build_openapi())
    if "--check" in args:
        current = OUTPUT.read_text(encoding="utf-8") if OUTPUT.exists() else ""
        if current != content:
            print(f"{OUTPUT} is out of date. Run: uv run python scripts/export_openapi.py")
            return 1
        return 0
    OUTPUT.write_text(content, encoding="utf-8", newline="\n")
    print(f"Wrote {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
