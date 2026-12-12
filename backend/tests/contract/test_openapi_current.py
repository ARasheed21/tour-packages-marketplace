from typing import Any

from scripts.export_openapi import build_openapi, main

SUCCESS = {"200", "201", "202", "204"}


def _operations(spec: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    return [
        (path, method, op)
        for path, item in spec["paths"].items()
        if path.startswith("/api/v1")
        for method, op in item.items()
    ]


def test_committed_openapi_is_current() -> None:
    assert main(["--check"]) == 0, "docs/openapi.json is stale: run scripts/export_openapi.py"


def test_every_operation_documents_success_and_error_envelope() -> None:
    spec = build_openapi()
    ops = _operations(spec)
    assert ops, "no /api/v1 operations found"
    for path, method, op in ops:
        codes = set(op["responses"])
        assert codes & SUCCESS, f"{method.upper()} {path} has no success response"
        default = op["responses"].get("default")
        assert default, f"{method.upper()} {path} has no default error response"
        ref = default["content"]["application/json"]["schema"]["$ref"]
        assert ref.endswith("/ErrorEnvelope")


def test_validation_errors_use_our_envelope() -> None:
    spec = build_openapi()
    assert "HTTPValidationError" not in spec["components"]["schemas"]
    for _, _, op in _operations(spec):
        if "422" in op["responses"]:
            ref = op["responses"]["422"]["content"]["application/json"]["schema"]["$ref"]
            assert ref.endswith("/ErrorEnvelope")


def test_page_info_fields_are_always_present() -> None:
    schemas = build_openapi()["components"]["schemas"]
    assert set(schemas["PageInfo"]["required"]) == {"limit", "next_cursor", "prev_cursor"}
    assert "total" in schemas["AdminPageInfo"]["required"]
