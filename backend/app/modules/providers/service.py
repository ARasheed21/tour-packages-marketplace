import uuid

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableError
from app.core.pagination import PageParams, decode_cursor, encode_cursor
from app.modules.audit.service import record_audit
from app.modules.providers.repository import ProviderRepository
from app.modules.providers.schemas import ProviderProfileUpdate
from app.modules.users.models import ApprovalStatus, ProviderProfile, User

A = ApprovalStatus
ALLOWED: dict[ApprovalStatus, set[ApprovalStatus]] = {
    A.pending: {A.approved, A.rejected},
    A.rejected: {A.pending},
    A.approved: {A.suspended},
    A.suspended: {A.approved},
}


def _invalid_transition(current: ApprovalStatus, target: ApprovalStatus) -> ConflictError:
    return ConflictError(
        "INVALID_STATE_TRANSITION",
        f"A provider cannot move from {current.value} to {target.value}.",
        {"from": current.value, "to": target.value},
    )


def _own_profile(user: User) -> ProviderProfile:
    if user.provider_profile is None:  # every provider user is created with a profile
        raise NotFoundError("Provider profile not found.")
    return user.provider_profile


class ProviderService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = ProviderRepository(session)

    # --- provider self-service -------------------------------------------------

    def get_own(self, user: User) -> ProviderProfile:
        return _own_profile(user)

    async def update_own(self, user: User, data: ProviderProfileUpdate) -> ProviderProfile:
        profile = _own_profile(user)
        if profile.approval_status is A.suspended:
            raise ForbiddenError("PROVIDER_SUSPENDED", "This provider account is suspended.")
        for field, value in data.model_dump(exclude_unset=True, mode="json").items():
            setattr(profile, field, value)
        await self.session.commit()
        await self.session.refresh(profile)
        return profile

    async def resubmit(self, user: User) -> ProviderProfile:
        profile = _own_profile(user)
        self._check(profile, A.pending)
        profile.approval_status = A.pending
        profile.rejection_reason = None
        await record_audit(
            self.session,
            actor_id=user.id,
            action="provider.resubmitted",
            entity_type="provider",
            entity_id=profile.id,
            metadata={"from": A.rejected.value, "to": A.pending.value},
        )
        await self.session.commit()
        await self.session.refresh(profile)
        return profile

    # --- admin moderation ------------------------------------------------------

    async def list_page(
        self, status: ApprovalStatus | None, params: PageParams
    ) -> tuple[list[ProviderProfile], str | None]:
        before: uuid.UUID | None = None
        if params.cursor:
            try:
                before = uuid.UUID(str(decode_cursor(params.cursor)["id"]))
            except (KeyError, ValueError) as exc:
                raise UnprocessableError(
                    "INVALID_CURSOR", "The pagination cursor is invalid."
                ) from exc
        rows = await self.repo.list_page(status, params.limit, before)
        has_more = len(rows) > params.limit
        rows = rows[: params.limit]
        next_cursor = encode_cursor({"id": str(rows[-1].id)}) if has_more and rows else None
        return rows, next_cursor

    async def approve(
        self, profile_id: uuid.UUID, admin: User, request: Request
    ) -> ProviderProfile:
        return await self._transition(profile_id, A.approved, admin, request, "provider.approved")

    async def reject(
        self, profile_id: uuid.UUID, reason: str, admin: User, request: Request
    ) -> ProviderProfile:
        return await self._transition(
            profile_id, A.rejected, admin, request, "provider.rejected", reason=reason
        )

    async def suspend(
        self, profile_id: uuid.UUID, admin: User, request: Request
    ) -> ProviderProfile:
        return await self._transition(profile_id, A.suspended, admin, request, "provider.suspended")

    async def on_suspended(self, profile: ProviderProfile) -> None:
        """Cascade hook: Plan 3 unpublishes tours, Plan 4 auto-rejects pending bookings."""

    # --- helpers ---------------------------------------------------------------

    @staticmethod
    def _check(profile: ProviderProfile, target: ApprovalStatus) -> None:
        if target not in ALLOWED[profile.approval_status]:
            raise _invalid_transition(profile.approval_status, target)

    async def _transition(
        self,
        profile_id: uuid.UUID,
        target: ApprovalStatus,
        admin: User,
        request: Request,
        action: str,
        reason: str | None = None,
    ) -> ProviderProfile:
        profile = await self.repo.get(profile_id, for_update=True)
        if profile is None:
            raise NotFoundError("Provider not found.")
        self._check(profile, target)
        previous = profile.approval_status
        profile.approval_status = target
        profile.rejection_reason = reason if target is A.rejected else None
        metadata: dict[str, str] = {"from": previous.value, "to": target.value}
        if reason is not None:
            metadata["reason"] = reason
        if target is A.suspended:
            await self.on_suspended(profile)
        await record_audit(
            self.session,
            actor_id=admin.id,
            action=action,
            entity_type="provider",
            entity_id=profile.id,
            metadata=metadata,
            request=request,
        )
        await self.session.commit()
        await self.session.refresh(profile)
        return profile
