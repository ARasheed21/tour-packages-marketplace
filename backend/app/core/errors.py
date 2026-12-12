from collections.abc import Sequence
from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.request_id import request_id_ctx

log = structlog.get_logger()

Details = dict[str, Any] | list[Any] | None


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | list[Any] | None = None
    request_id: str | None = None


class ErrorEnvelope(BaseModel):
    """Every error response uses this shape."""

    error: ErrorBody


class AppError(Exception):
    """Base for all expected, client-facing errors."""

    def __init__(self, code: str, message: str, status_code: int, details: Details = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details


class NotFoundError(AppError):
    def __init__(self, message: str = "Resource not found.", details: Details = None) -> None:
        super().__init__("NOT_FOUND", message, 404, details)


class ConflictError(AppError):
    def __init__(self, code: str, message: str, details: Details = None) -> None:
        super().__init__(code, message, 409, details)


class ForbiddenError(AppError):
    def __init__(
        self,
        code: str = "FORBIDDEN",
        message: str = "You do not have permission to perform this action.",
        details: Details = None,
    ) -> None:
        super().__init__(code, message, 403, details)


class UnauthenticatedError(AppError):
    def __init__(
        self,
        code: str = "UNAUTHENTICATED",
        message: str = "Authentication is required.",
        details: Details = None,
    ) -> None:
        super().__init__(code, message, 401, details)


class UnprocessableError(AppError):
    def __init__(self, code: str, message: str, details: Details = None) -> None:
        super().__init__(code, message, 422, details)


def error_body(code: str, message: str, details: Details = None) -> dict[str, Any]:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details,
            "request_id": request_id_ctx.get(),
        }
    }


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: Details = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        error_body(code, message, details), status_code=status_code, headers=headers
    )


_HTTP_CODES = {400: "BAD_REQUEST", 404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}


async def _app_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)
    retry_after = getattr(exc, "retry_after", None)
    headers = {"Retry-After": str(retry_after)} if retry_after is not None else None
    return error_response(exc.status_code, exc.code, exc.message, exc.details, headers=headers)


def _field_path(loc: Sequence[int | str], body: Any) -> Sequence[int | str]:
    """Where the field is in the request, without "body" or "query" in front.

    For a body with several variants, Pydantic puts the variant's name first, as in
    ("body", "cancelled", "reason") for {"status": "cancelled"}. Clients did not send that."""
    path = loc[1:]
    if (
        len(path) > 1
        and loc[0] == "body"
        and isinstance(body, dict)
        and path[0] not in body
        and path[0] in body.values()
    ):
        return path[1:]
    return path


async def _validation_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    details = [
        {
            "field": ".".join(str(p) for p in _field_path(err.get("loc", ()), exc.body)),
            "reason": err.get("msg", "invalid"),
        }
        for err in exc.errors()
    ]
    return error_response(422, "VALIDATION_ERROR", "The request is invalid.", details)


async def _http_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    code = _HTTP_CODES.get(exc.status_code, f"HTTP_{exc.status_code}")
    message = exc.detail if isinstance(exc.detail, str) else "Request failed."
    if exc.status_code == 404:
        message = "Resource not found."
    headers = dict(exc.headers) if exc.headers else None
    return error_response(exc.status_code, code, message, headers=headers)


async def _unhandled_error(_: Request, exc: Exception) -> JSONResponse:
    log.error("unhandled_exception", exc_info=exc)
    return internal_error_response()


def internal_error_response() -> JSONResponse:
    return error_response(500, "INTERNAL_ERROR", "An unexpected error occurred.")


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(Exception, _unhandled_error)
