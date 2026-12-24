import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import Request
from sqlalchemy import Select, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.core.db import contains_pattern, count_rows
from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.core.pagination import PageParams, id_from_cursor, split_page
from app.modules.audit.service import record
from app.modules.auth.repository import AuthRepository
from app.modules.bookings.closing import apply_many
from app.modules.bookings.models import CancelledBy
from app.modules.bookings.repository import BookingRepository
from app.modules.bookings.states import BookingAction
from app.modules.providers.service import ProviderService
from app.modules.users.models import User, UserRole, UserStatus

_TRAVELER_UNAVAILABLE = "This traveler is no longer available, so the request was closed."


@dataclass(frozen=True)
class UserFilters:
    role: UserRole | None = None
    status: UserStatus | None = None
    q: str | None = None


def _filtered(filters: UserFilters) -> Select[User]:
    stmt = select(User)
    if filters.role is not None:
        stmt = stmt.where(User.role == filters.role)
    if filters.status is not None:
        stmt = stmt.where(User.status == filters.status)
    if filters.q:
        pattern = contains_pattern(filters.q)
        stmt = stmt.where(
            or_(User.name.ilike(pattern, escape="\\"), User.email.ilike(pattern, escape="\\"))
        )
    return stmt


class UserAdminService:
    """What platform admins do to accounts."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        # Requests that a suspension closed. The other side has to hear about it.
        self.closed_requests: list[uuid.UUID] = []

    async def list_page(
        self, filters: UserFilters, params: PageParams
    ) -> tuple[list[User], str | None, int]:
        stmt = _filtered(filters)
        total = await count_rows(self.session, stmt)
        if (before_id := id_from_cursor(params.cursor)) is not None:
            stmt = stmt.where(User.id < before_id)
        stmt = stmt.order_by(User.id.desc()).limit(params.limit + 1)
        rows = list((await self.session.execute(stmt)).scalars())
        return *split_page(rows, params.limit), total

    async def get(self, user_id: uuid.UUID) -> User:
        user = await self.session.get(User, user_id, populate_existing=True)
        if user is None:
            raise NotFoundError("User not found.")
        return user

    async def set_status(
        self,
        user_id: uuid.UUID,
        target: UserStatus,
        reason: str | None,
        admin: User,
        request: Request | None,
    ) -> User:
        admin_id = admin.id
        if user_id == admin_id:
            raise ConflictError(
                "CANNOT_CHANGE_OWN_STATUS", "You cannot change the status of your own account."
            )
        user = await self._lock(user_id, admin_id)
        previous = user.status
        if previous is target:
            raise ConflictError(
                "INVALID_STATE_TRANSITION",
                f"This account is already {target.value}.",
                {"from": previous.value, "to": target.value},
            )
        user.status = target
        # Also when reactivating: a refresh during the suspension may have left a new token.
        await AuthRepository(self.session).revoke_all_for_user(user_id, datetime.now(UTC))
        if target is UserStatus.suspended and user.provider_profile is not None:
            # Nobody could answer their bookings, so their tours must not stay open.
            providers = ProviderService(self.session)
            await providers.suspend_with_account(user.provider_profile.id, admin, request)
            self.closed_requests += providers.closed_requests
        await record(
            self.session,
            AuditEntry(
                actor_id=admin_id,
                action="user.suspended" if target is UserStatus.suspended else "user.reactivated",
                entity_type="user",
                entity_id=user_id,
                changes={"status": [previous.value, target.value]},
                note=reason,
            ),
        )
        await self.session.commit()
        if target is UserStatus.suspended:
            # After the commit: creating a booking locks the account, so none can follow.
            waiting = await BookingRepository(self.session).uncertain_of_traveler(user_id)
            self.closed_requests += await apply_many(
                self.session,
                [booking_id for booking_id, _ in waiting],
                BookingAction.cancel,
                actor_id=admin_id,
                request=request,
                audit_reason="traveler_suspended",
                cancelled_by=CancelledBy.system,
                reason=_TRAVELER_UNAVAILABLE,
            )
        return await self.get(user_id)

    async def _lock(self, user_id: uuid.UUID, admin_id: uuid.UUID) -> User:
        """Lock both accounts, so that two admins cannot suspend each other at once."""
        stmt = (
            select(User)
            .where(User.id.in_([user_id, admin_id]))
            .order_by(User.id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
        locked = {u.id: u for u in (await self.session.execute(stmt)).scalars()}
        if locked[admin_id].status is UserStatus.suspended:
            raise ForbiddenError("ACCOUNT_SUSPENDED", "This account is suspended.")
        if user_id not in locked:
            raise NotFoundError("User not found.")
        return locked[user_id]
