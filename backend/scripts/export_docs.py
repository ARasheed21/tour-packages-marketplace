"""Write docs/error-catalog.md and docs/authorization-matrix.md. Use --check in CI."""

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # allow `python scripts/x.py`

import sys
from collections.abc import Iterable
from pathlib import Path

from app.core.error_catalog import CATALOG
from scripts.access_matrix import ACCESS, REFUSED, Access, Caller, is_owned

DOCS = Path(__file__).resolve().parents[2] / "docs"
_GENERATED = "<!-- Written by backend/scripts/export_docs.py. Do not edit by hand. -->"


def _table(header: Iterable[str], rows: Iterable[Iterable[str]]) -> str:
    header = list(header)
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join(f"| {' | '.join(line)} |" for line in lines)


def error_catalog() -> str:
    table = _table(
        ("Status", "Code", "Meaning"), ((str(e.status), f"`{e.code}`", e.meaning) for e in CATALOG)
    )
    return f"""{_GENERATED}

# Error catalog

Every error has the same shape: `{{"error": {{"code", "message", "details", "request_id"}}}}`.
Decide on `code`. `message` is for people and its wording may change.
The codes of each operation are in `x-error-codes` of the [API contract](openapi.json).

{table}
"""


def authorization_matrix() -> str:
    callers = _table(
        ("Level", *Caller),
        (
            (f"**{level}**", *(REFUSED[level].get(caller, "yes") for caller in Caller))
            for level in Access
        ),
    )
    operations = _table(
        ("Operation", "Level", "Only their own"),
        (
            (f"`{operation}`", level, "yes" if is_owned(operation) else "")
            for operation, level in ACCESS.items()
        ),
    )
    return f"""{_GENERATED}

# Authorization matrix

Who may call what. `backend/tests/security/test_access_matrix.py` calls every operation as every
kind of caller and compares the answers with these tables.

## Levels

{callers}

A refresh cookie is checked instead of an access token, so who the caller is does not matter there.
A suspended account is refused on its next request, even while its access token is still valid.

## Operations

"Only their own" means the operation answers `404 NOT_FOUND` for an object that belongs to somebody
else, exactly as if it did not exist. Lists only ever contain the caller's own objects.

{operations}

`GET /metrics` is not part of the API contract. It is open on a developer's machine. When hosted it
needs the token in `METRICS_TOKEN`, and without that setting it answers 404.
"""


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    stale = False
    documents = {
        "error-catalog.md": error_catalog(),
        "authorization-matrix.md": authorization_matrix(),
    }
    for name, content in documents.items():
        path = DOCS / name
        if "--check" not in args:
            path.write_text(content, encoding="utf-8", newline="\n")
            print(f"Wrote {path}")
        elif not path.exists() or path.read_text(encoding="utf-8") != content:
            print(f"{path} is out of date. Run: uv run python scripts/export_docs.py")
            stale = True
    return int(stale)


if __name__ == "__main__":
    raise SystemExit(main())
