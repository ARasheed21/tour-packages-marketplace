import uuid

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry, diff
from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.core.pagination import PageParams, id_from_cursor, split_page
from app.modules.audit.service import record
from app.modules.bookings.closing import SUSPENDING_SECONDS, close_requests_of_suspended
from app.modules.media import api as media_api
from app.modules.providers.events import publish_provider_decision
from app.modules.providers.logos import PURPOSE, TARGET
from app.modules.providers.repository import ProviderFilters, ProviderRepository
from app.modules.providers.schemas import ProviderProfileUpdate
from app.modules.tours.repository import TourRepository
from app.modules.users.models import ApprovalStatus, ProviderProfile, User, UserStatus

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
        # Requests that a suspension closed. Their travelers have to hear about it.

    # --- provider self-service -------------------------------------------------

    def get_own(self, user: User) -> ProviderProfile:
        return _own_profile(user)

    async def update_own(
        self, user: User, data: ProviderProfileUpdate, media: media_api.MediaContext
    ) -> ProviderProfile:
        # Locked, so two changes of the logo can't leave a file behind (lock order: profile,
        # then media).
        profile = await self.get(_own_profile(user).id, for_update=True)
        if profile.approval_status is A.suspended:
            raise ForbiddenError("PROVIDER_SUSPENDED", "This provider account is suspended.")
        sent = data.model_dump(exclude_unset=True)
        before = {field: getattr(profile, field) for field in sent}
        # Names only, because the rest can be personal. A rename is kept in full: nobody
        # reviews the new name, so an admin must be able to see the old one.
        if changes := diff(before, sent, redact=sent.keys() - {"business_name"}):
            if "logo_media_id" in changes:
                await self._change_logo(profile, sent["logo_media_id"], media)
            for field, value in sent.items():
                setattr(profile, field, value)
            await record(
                self.session,
                AuditEntry(
                    actor_id=user.id,
                    action="provider.profile_updated",
                    entity_type="provider",
                    entity_id=profile.id,
                    changes=changes,
                ),
            )
        await self.session.commit()
        await self.session.refresh(profile)
        return profile

    async def _change_logo(
        self, profile: ProviderProfile, new: uuid.UUID | None, media: media_api.MediaContext
    ) -> None:
        if new is not None:
            await media_api.attach(
                self.session,
                media,
                new,
                owner_id=profile.user_id,
                purpose=PURPOSE,
                target=(TARGET, profile.id),
            )
        old, profile.logo_media_id = profile.logo_media_id, new
        await self.session.flush()  # the profile lets go of the old file before it goes
        if old is not None:
            await media_api.detach(self.session, media, [old])

    async def resubmit(self, user: User, request: Request | None) -> ProviderProfile:
        profile = _own_profile(user)
        self._check(profile, A.pending)
        profile.approval_status = A.pending
        profile.rejection_reason = None
        await record(
            self.session,
            AuditEntry(
                actor_id=user.id,
                action="provider.resubmitted",
                entity_type="provider",
                entity_id=profile.id,
                changes={"status": [A.rejected.value, A.pending.value]},
            ),
        )
        await self.session.commit()
        await self.session.refresh(profile)
        return profile

    # --- admin moderation ------------------------------------------------------

    async def list_page(
        self, filters: ProviderFilters, params: PageParams
    ) -> tuple[list[ProviderProfile], str | None, int]:
        rows = await self.repo.list_page(filters, params.limit, id_from_cursor(params.cursor))
        return *split_page(rows, params.limit), await self.repo.count(filters)

    async def get(self, profile_id: uuid.UUID, *, for_update: bool = False) -> ProviderProfile:
        profile = await self.repo.get(profile_id, for_update=for_update)
        if profile is None:
            raise NotFoundError("Provider not found.")
        return profile

    async def approve(
        self, profile_id: uuid.UUID, admin: User, request: Request | None
    ) -> ProviderProfile:
        return await self._transition(profile_id, A.approved, admin, request, "provider.approved")

    async def reject(
        self, profile_id: uuid.UUID, reason: str, admin: User, request: Request | None
    ) -> ProviderProfile:
        return await self._transition(
            profile_id, A.rejected, admin, request, "provider.rejected", reason=reason
        )

    async def suspend(
        self, profile_id: uuid.UUID, admin: User, request: Request | None
    ) -> ProviderProfile:
        admin_id = admin.id
        await self._transition(profile_id, A.suspended, admin, request, "provider.suspended")
        await self.close_requests(profile_id, admin_id, request)
        return await self.get(profile_id)

    async def set_online_payments(
        self, profile_id: uuid.UUID, enabled: bool, admin: User
    ) -> ProviderProfile:
        profile = await self.get(profile_id, for_update=True)
        if profile.online_payments != enabled:
            await record(
                self.session,
                AuditEntry(
                    actor_id=admin.id,
                    action="provider.online_payments_changed",
                    entity_type="provider",
                    entity_id=profile.id,
                    changes={"online_payments": [profile.online_payments, enabled]},
                ),
            )
            profile.online_payments = enabled
        await self.session.commit()
        await self.session.refresh(profile)
        return profile

    async def suspend_with_account(
        self, profile_id: uuid.UUID, admin: User, request: Request | None
    ) -> None:
        """Suspend the profile behind an account that is being suspended, if it is approved.

        Locks the profile either way, so an approval waits and then sees the account's new
        status. The caller commits, and then calls close_requests."""
        profile = await self.get(profile_id, for_update=True)
        if profile.approval_status is A.approved:
            await self._apply(profile, A.suspended, admin, request, "provider.suspended")

    async def close_requests(
        self, profile_id: uuid.UUID, admin_id: uuid.UUID, request: Request | None
    ) -> None:
        """Close the open booking requests of a provider whose suspension is committed: their
        tours are offline by then, so no new one can follow. What takes longer than an admin
        should wait is finished in the background (finish_suspensions)."""
        await close_requests_of_suspended(
            self.session,
            provider_id=profile_id,
            actor_id=admin_id,
            request=request,
            seconds=SUSPENDING_SECONDS,
        )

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
        request: Request | None,
        action: str,
        reason: str | None = None,
    ) -> ProviderProfile:
        profile = await self.get(profile_id, for_update=True)
        self._check(profile, target)
        if target is A.approved and profile.user.status is UserStatus.suspended:
            raise ConflictError(
                "ACCOUNT_SUSPENDED", "Reactivate this provider's user account first."
            )
        await self._apply(profile, target, admin, request, action, reason)
        if target in (A.approved, A.rejected):
            await publish_provider_decision(
                self.session,
                profile,
                approved=target is A.approved,
                reason=reason,
                actor_id=admin.id,
            )
        await self.session.commit()
        await self.session.refresh(profile)
        return profile

    async def _apply(
        self,
        profile: ProviderProfile,
        target: ApprovalStatus,
        admin: User,
        request: Request | None,
        action: str,
        reason: str | None = None,
    ) -> None:
        """Change a locked profile, with everything that follows from it. The caller commits."""
        previous = profile.approval_status
        profile.approval_status = target
        profile.rejection_reason = reason if target is A.rejected else None
        metadata = None
        if target is A.suspended:
            # A number, not the ids: an entry has a limited size, a provider's tours don't.
            offline = await TourRepository(self.session).unpublish_all(profile.id)
            metadata = {"unpublished_tours": len(offline)}
        await record(
            self.session,
            AuditEntry(
                actor_id=admin.id,
                action=action,
                entity_type="provider",
                entity_id=profile.id,
                changes={"status": [previous.value, target.value]},
                note=reason,
                metadata=metadata,
            ),
        )
