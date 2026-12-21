from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

from app.core.error_catalog import describe

ENVELOPE_REF = "#/components/schemas/ErrorEnvelope"
_ERROR_CONTENT = {"application/json": {"schema": {"$ref": ENVELOPE_REF}}}


def _implied_errors(operation: dict[str, Any]) -> dict[int, list[str]]:
    """Errors that follow from what the operation takes, so no route has to repeat them."""
    parameters = operation.get("parameters", [])
    errors: dict[int, list[str]] = {}
    if operation.get("security"):
        errors[401] = ["UNAUTHENTICATED", "TOKEN_EXPIRED", "SESSION_ENDED"]
        errors[403] = ["ACCOUNT_SUSPENDED"]
        if operation["tags"] not in (["me"], ["notifications"]):  # the rest is for one role
            errors[403].append("FORBIDDEN")
    if any(p["in"] == "query" for p in parameters):
        errors[414] = ["URI_TOO_LONG"]
    if any(p["in"] == "path" for p in parameters):
        errors[404] = ["NOT_FOUND"]
    if "requestBody" in operation:
        errors[400] = ["BAD_REQUEST"]
        errors[413] = ["PAYLOAD_TOO_LARGE"]
        if "application/json" in operation["requestBody"].get("content", {}):
            errors[415] = ["UNSUPPORTED_MEDIA_TYPE"]
    if parameters or "requestBody" in operation:
        errors[422] = ["VALIDATION_ERROR"]
    if any(p["name"] == "cursor" for p in parameters):
        errors[422].append("INVALID_CURSOR")
    return errors


def _document_errors(operation: dict[str, Any]) -> None:
    """Our error envelope and codes, instead of FastAPI's default validation schema."""
    responses = operation["responses"]
    errors = _implied_errors(operation)
    for status, response in responses.items():
        if "x-error-codes" in response:
            known = errors.setdefault(int(status), [])
            known.extend(c for c in response["x-error-codes"] if c not in known)
    for status, codes in sorted(errors.items()):
        responses[str(status)] = {
            "description": describe(status, codes),
            "content": _ERROR_CONTENT,
            "x-error-codes": codes,
        }
    responses["default"] = {"description": "Error", "content": _ERROR_CONTENT}


def install_openapi(app: FastAPI) -> None:
    def custom_openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        spec = get_openapi(
            title=app.title, version=app.version, description=app.description, routes=app.routes
        )
        for item in spec["paths"].values():
            for operation in item.values():
                _document_errors(operation)
        schemas = spec["components"]["schemas"]
        schemas.pop("HTTPValidationError", None)
        schemas.pop("ValidationError", None)
        app.openapi_schema = spec
        return spec

    app.openapi = custom_openapi  # type: ignore[method-assign]
