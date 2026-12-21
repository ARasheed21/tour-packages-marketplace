"""The error envelope every answer uses, and the codes the gateway itself answers with."""

from typing import Any, NamedTuple

from fastapi import Request
from fastapi.responses import JSONResponse

from app.gateway.state import request_id_ctx

Details = dict[str, Any] | list[Any] | None


class GatewayError(Exception):
    """An expected, client-facing error. The app's own errors subclass it, so there is one
    envelope and one handler."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int,
        details: Details = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details
        self.headers = headers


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


async def gateway_error_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, GatewayError)
    headers = dict(exc.headers or {})
    retry_after = getattr(exc, "retry_after", None)
    if retry_after is not None:
        headers.setdefault("Retry-After", str(retry_after))
    return error_response(
        exc.status_code, exc.code, exc.message, exc.details, headers=headers or None
    )


class ErrorCode(NamedTuple):
    status: int
    code: str
    meaning: str


# Merged into the app's error catalog (docs/error-catalog.md).
GATEWAY_ERRORS = (
    ErrorCode(400, "IDEMPOTENCY_KEY_REQUIRED", "This operation needs an `Idempotency-Key` header."),
    ErrorCode(401, "GOOGLE_TOKEN_INVALID", "Google's sign-in token was refused. Try again."),
    ErrorCode(401, "SESSION_ENDED", "This sign-in was ended (signed out elsewhere, or too old)."),
    ErrorCode(403, "INSUFFICIENT_SCOPE", "The API key lacks a scope this operation needs."),
    ErrorCode(403, "BLOCKED", "Requests from this address are blocked for now."),
    ErrorCode(403, "HUMAN_CHECK_FAILED", "The form's bot check is missing or was refused."),
    ErrorCode(403, "EDGE_REQUIRED", "Call the API through the website's address."),
    ErrorCode(
        409, "IDEMPOTENCY_IN_PROGRESS", "A request with this key is still running. Retry soon."
    ),
    ErrorCode(414, "URI_TOO_LONG", "The address is over 32 KB or has over 50 query parameters."),
    ErrorCode(422, "IDEMPOTENCY_KEY_REUSED", "The key was already used for a different request."),
    ErrorCode(431, "HEADERS_TOO_LARGE", "The request's headers are over 16 KB."),
    ErrorCode(502, "UPSTREAM_UNAVAILABLE", "An outside service we depend on is not answering."),
    ErrorCode(504, "TIMEOUT", "The request took too long and was stopped. Try again."),
    ErrorCode(504, "UPSTREAM_TIMEOUT", "An outside service we depend on took too long."),
)
