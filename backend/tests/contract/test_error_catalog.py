import ast
import re
from pathlib import Path

import pytest

from app.core.error_catalog import CATALOG, documents
from scripts.export_docs import main
from scripts.export_openapi import build_openapi

APP = Path(__file__).resolve().parents[2] / "app"


def _codes_in_the_code() -> set[str]:
    files = [f for f in APP.rglob("*.py") if f.name != "error_catalog.py"]
    strings = {
        node.value
        for f in files
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8")))
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }
    return {
        s
        for s in strings
        if re.fullmatch(r"[A-Z]+(_[A-Z]+)+|FORBIDDEN|UNAUTHENTICATED|BLOCKED|TIMEOUT", s)
    }


def test_the_catalog_lists_exactly_the_codes_in_use() -> None:
    assert {e.code for e in CATALOG} == _codes_in_the_code()


def test_every_documented_code_is_in_the_catalog() -> None:
    known = {(e.code, e.status) for e in CATALOG}
    for path, item in build_openapi()["paths"].items():
        for operation in item.values():
            for status, response in operation["responses"].items():
                for code in response.get("x-error-codes", []):
                    assert (code, int(status)) in known, path


def test_common_errors_are_documented() -> None:
    paths = build_openapi()["paths"]
    booking = paths["/api/v1/provider/bookings/{booking_id}/accept"]["post"]["responses"]
    assert booking["401"]["x-error-codes"] == ["UNAUTHENTICATED", "TOKEN_EXPIRED", "SESSION_ENDED"]
    assert set(booking["403"]["x-error-codes"]) == {
        "ACCOUNT_SUSPENDED",
        "FORBIDDEN",
        "PROVIDER_NOT_APPROVED",
        "PROVIDER_SUSPENDED",
    }
    assert booking["404"]["x-error-codes"] == ["NOT_FOUND"]
    assert "TOUR_DATE_PASSED" in booking["409"]["x-error-codes"]
    assert "401" not in paths["/api/v1/tours"]["get"]["responses"]
    assert "429" in paths["/api/v1/auth/login"]["post"]["responses"]


def test_unknown_codes_cannot_be_documented() -> None:
    with pytest.raises(KeyError):
        documents("NO_SUCH_CODE")


def test_committed_documents_are_current() -> None:
    assert main(["--check"]) == 0, "run: uv run python scripts/export_docs.py"
