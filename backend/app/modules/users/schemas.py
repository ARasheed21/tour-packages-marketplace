import uuid
from datetime import datetime

from pydantic import field_validator

from app.core.schemas import Name, Phone, RequestModel, ResponseModel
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


class UpdateMeRequest(RequestModel):
    """Partial update. `phone` may be cleared with null; `name` may not."""

    name: Name | None = None
    phone: Phone | None = None

    @field_validator("name", mode="before")
    @classmethod
    def _name_not_null(cls, v: object) -> object:
        if v is None:
            raise ValueError("name cannot be null")
        return v
