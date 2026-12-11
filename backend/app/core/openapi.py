from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

ENVELOPE_REF = "#/components/schemas/ErrorEnvelope"
_ERROR_CONTENT = {"application/json": {"schema": {"$ref": ENVELOPE_REF}}}


def install_openapi(app: FastAPI) -> None:
    """Document our error envelope instead of FastAPI's default validation schema."""

    def custom_openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        spec = get_openapi(
            title=app.title, version=app.version, description=app.description, routes=app.routes
        )
        for item in spec.get("paths", {}).values():
            for op in item.values():
                responses = op.setdefault("responses", {})
                if "422" in responses:
                    responses["422"] = {
                        "description": "Validation error",
                        "content": _ERROR_CONTENT,
                    }
                responses["default"] = {"description": "Error", "content": _ERROR_CONTENT}
        schemas = spec.setdefault("components", {}).setdefault("schemas", {})
        schemas.pop("HTTPValidationError", None)
        schemas.pop("ValidationError", None)
        app.openapi_schema = spec
        return spec

    app.openapi = custom_openapi  # type: ignore[method-assign]
