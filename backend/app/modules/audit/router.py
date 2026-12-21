import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import AfterValidator, AwareDatetime, StringConstraints

from app.contracts.audit import ActorType
from app.core.deps import AdminUser, SessionDep
from app.core.error_catalog import documents
from app.core.pagination import AdminPage, AdminPageInfo, PageParamsDep, id_from_cursor, split_page
from app.core.schemas import reject_nul
from app.gateway import Key, RateLimiterDep, RatePolicy
from app.modules.audit.ports import ActorDirectory
from app.modules.audit.repository import AuditFilters, AuditRepository
from app.modules.audit.schemas import AuditEventOut, AuditVerifyOut
from app.modules.audit.seal import verify

admin_router = APIRouter(prefix="/admin/audit-events", tags=["admin: audit log"])

_Word = Annotated[str, StringConstraints(max_length=80), AfterValidator(reject_nul)]


def _in_utc(value: datetime) -> datetime:
    try:
        return value.astimezone(UTC)
    except OverflowError:
        raise ValueError("The time is out of range.") from None


_Time = Annotated[AwareDatetime, AfterValidator(_in_utc)]


def _actor_directory(request: Request) -> ActorDirectory:
    directory: ActorDirectory = request.app.state.audit_actors
    return directory


@admin_router.get("", response_model=AdminPage[AuditEventOut])
async def list_audit_events(
    _: AdminUser,
    session: SessionDep,
    page: PageParamsDep,
    directory: Annotated[ActorDirectory, Depends(_actor_directory)],
    actor_id: uuid.UUID | None = None,
    actor_type: Annotated[
        ActorType | None, Query(description='"system" is what the platform did by itself.')
    ] = None,
    action: Annotated[_Word | None, Query(description='For example "tour.approved".')] = None,
    entity_type: Annotated[_Word | None, Query(description='For example "tour".')] = None,
    entity_id: uuid.UUID | None = None,
    created_from: _Time | None = None,
    created_to: _Time | None = None,
) -> AdminPage[AuditEventOut]:
    """Who changed what, newest first."""
    filters = AuditFilters(
        actor_id, actor_type, action, entity_type, entity_id, created_from, created_to
    )
    repo = AuditRepository(session)
    rows = await repo.list_page(filters, page.limit, id_from_cursor(page.cursor))
    items, next_cursor = split_page(rows, page.limit)
    actors = await directory.names(session, {e.actor_id for e in items if e.actor_id})
    total = await repo.count(filters)
    return AdminPage[AuditEventOut](
        items=[AuditEventOut.build(e, actors) for e in items],
        page=AdminPageInfo(limit=page.limit, next_cursor=next_cursor, total=total),
    )


AUDIT_VERIFY = RatePolicy("audit-verify", "30/minute", key=Key.principal)  # 5000 entries each


async def _limit_verify(admin: AdminUser, limiter: RateLimiterDep, request: Request) -> None:
    await limiter.hit(AUDIT_VERIFY, str(admin.id), request=request)


@admin_router.get(
    "/verify",
    response_model=AuditVerifyOut,
    responses=documents("RATE_LIMITED"),
    dependencies=[Depends(_limit_verify)],
)
async def verify_audit_chain(
    session: SessionDep,
    from_seq: Annotated[
        int | None,
        Query(ge=0, le=2**63 - 1, description="The `next_from_seq` of the previous call."),
    ] = None,
) -> AuditVerifyOut:
    """Recompute the seals of the log, from its oldest kept entry to the last sealed one: up to
    5000 entries or 10 seconds per call. Entries are sealed by the scheduled jobs, a few minutes
    after they're written. Sign-ins and password resets aren't sealed."""
    result = await verify(session, from_seq)
    return AuditVerifyOut(
        ok=result.ok,
        checked=result.checked,
        first_bad_seq=result.first_bad_seq,
        next_from_seq=result.next_from_seq,
        head_seq=result.head_seq,
    )
