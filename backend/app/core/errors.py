from collections.abc import Sequence, Set
from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.background import BackgroundTask
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.db import DatabaseUnavailable, is_unavailable, took_too_long
from app.gateway.errors import Details, GatewayError, error_body, error_response

log = structlog.get_logger()

__all__ = ["Details", "error_body", "error_response"]


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | list[Any] | None = None
    request_id: str | None = None


class ErrorEnvelope(BaseModel):
    """Every error response uses this shape."""

    error: ErrorBody


class AppError(GatewayError):
    """Base for all expected, client-facing errors. The gateway's handler answers them."""

    def __init__(self, code: str, message: str, status_code: int, details: Details = None) -> None:
        super().__init__(code, message, status_code, details)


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


_HTTP_CODES = {400: "BAD_REQUEST", 404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}


# More than any form has fields. A body can hold far more mistakes than anyone would read.
MAX_REPORTED_ERRORS = 50


def _field_path(loc: Sequence[int | str], body: Any, variants: Set[str]) -> Sequence[int | str]:
    """Where the field is in the request, without "body" or "query" in front.

    For a body with several variants, Pydantic puts the variant's name first, as in
    ("body", "cancelled", "reason") for {"status": "cancelled"}. Clients did not send that.
    `variants` are the texts in the body that can be such a name."""
    path = loc[1:]
    if (
        len(path) > 1
        and loc[0] == "body"
        and isinstance(body, dict)
        and path[0] not in body
        and path[0] in variants
    ):
        return path[1:]
    return path


async def _validation_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    body = exc.body
    # Once per request: with a search per error, a big body would keep the server busy for minutes.
    variants = {v for v in body.values() if isinstance(v, str)} if isinstance(body, dict) else set()
    details = [
        {
            "field": ".".join(str(p) for p in _field_path(err.get("loc", ()), body, variants)),
            "reason": err.get("msg", "invalid"),
        }
        for err in exc.errors()[:MAX_REPORTED_ERRORS]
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


async def _pool_timeout(_: Request, exc: Exception) -> JSONResponse:
    """Every database connection stayed busy for the pool's whole wait: too many at once."""
    log.warning("db_pool_timeout")
    return error_response(
        503, "SERVER_BUSY", "The server is busy. Please try again.", headers={"Retry-After": "2"}
    )


def _reason(exc: Exception) -> str:
    """The class only: a message can hold data."""
    return type(exc.orig).__name__ if isinstance(exc, DBAPIError) else str(exc)


async def _database_error(request: Request, exc: Exception) -> JSONResponse:
    """A visitor can try again after these two. Every other one is a bug."""
    if is_unavailable(exc):
        log.error("db_unavailable", error=_reason(exc))
        answer = error_response(
            503,
            "DB_UNAVAILABLE",
            "Something is not working right now. Please try again in a moment.",
            headers={"Retry-After": "5"},
        )
        alerts = getattr(request.app.state, "error_alerts", None)
        if alerts is not None:
            answer.background = BackgroundTask(alerts.database_unavailable)
        return answer
    if isinstance(exc, DBAPIError) and took_too_long(exc):
        log.warning("db_statement_timeout")
        return error_response(504, "TIMEOUT", "The request took too long. Try again.")
    raise exc


def register_exception_handlers(app: FastAPI) -> None:
    """The app's handlers. The gateway's install adds the one for AppError (a GatewayError)."""
    app.add_exception_handler(PoolTimeoutError, _pool_timeout)
    app.add_exception_handler(DatabaseUnavailable, _database_error)
    app.add_exception_handler(DBAPIError, _database_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(Exception, _unhandled_error)
