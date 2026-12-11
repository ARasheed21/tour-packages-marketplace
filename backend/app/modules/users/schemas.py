import uuid
from datetime import datetime

from app.core.schemas import Name, PatchModel, Phone, ResponseModel
from app.modules.users.models import ApprovalStatus, User, UserRole, UserStatus


class ProviderSummaryOut(ResponseModel):
    id: uuid.UUID
    business_name: str
    approval_status: ApprovalStatus


class UserOut(ResponseModel):
    id: uuid.UUID
    name: str
    email: str
    role: UserRole
    status: UserStatus
    phone: str | None
    created_at: datetime
    provider: ProviderSummaryOut | None

    @classmethod
    def from_user(cls, user: User) -> "UserOut":
        profile = user.provider_profile
        return cls(
            id=user.id,
            name=user.name,
            email=user.email,
            role=user.role,
            status=user.status,
            phone=user.phone,
            created_at=user.created_at,
            provider=ProviderSummaryOut.model_validate(profile) if profile else None,
        )


class UpdateMeRequest(PatchModel):
    """Partial update. `phone` may be cleared with null; `name` may not."""

    NULLABLE = frozenset({"phone"})

    name: Name | None = None
    phone: Phone | None = None
