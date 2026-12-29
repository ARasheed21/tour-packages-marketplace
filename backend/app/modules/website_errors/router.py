"""Errors in visitors' browsers, which otherwise nobody hears of."""

import structlog
from fastapi import APIRouter, Request, Response, status

from app.core.error_catalog import documents
from app.gateway import Key, RatePolicy, rate_limit
from app.modules.website_errors.schemas import WebsiteErrorIn

log = structlog.get_logger()

router = APIRouter(prefix="/website-errors", tags=["website"])

ERRORS = RatePolicy("website-errors", "10/minute")  # per address
ERRORS_ALL = RatePolicy("website-errors-all", "2000/day", key=Key.global_)  # everyone together


@router.post(
    "",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    responses=documents("RATE_LIMITED"),
    dependencies=[rate_limit(ERRORS, ERRORS_ALL)],
)
async def report_error(body: WebsiteErrorIn, request: Request) -> None:
    """Report that the website broke in this browser. Anonymous, and without the error's message,
    which can hold what somebody typed. It is only logged and counted."""
    # `caused_by`, as in background work: this request has an id of its own.
    log.error("website_error", caused_by=body.request_id, **body.model_dump(exclude={"request_id"}))
    request.app.state.metrics.website_error(body.kind)
