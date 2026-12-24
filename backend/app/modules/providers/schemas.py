import uuid
from datetime import datetime
from typing import Annotated, Self

from pydantic import EmailStr, Field, StringConstraints

from app.core.schemas import PatchModel, Phone, RequestModel, ResponseModel
from app.modules.providers.logos import Logos
from app.modules.users.models import ApprovalStatus, ProviderProfile, UserStatus

BusinessName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)
]


class ProviderProfileOut(ResponseModel):
    id: uuid.UUID
    business_name: str
    description: str | None
    phone: str | None
    location: str | None
    contact_email: str | None
    logo_url: str | None = Field(description="The uploaded logo, from our own storage.")
    approval_status: ApprovalStatus
    rejection_reason: str | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def build(cls, profile: ProviderProfile, logos: Logos) -> Self:
        values = {n: getattr(profile, n) for n in cls.model_fields if n != "logo_url"}
        return cls.model_validate({**values, "logo_url": logos.url(profile)})


class ProviderProfileUpdate(PatchModel):
    NULLABLE = frozenset({"description", "phone", "location", "contact_email", "logo_media_id"})

    business_name: BusinessName | None = None
    description: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)] | None
    ) = None
    phone: Phone | None = None
    location: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] | None = None
    contact_email: EmailStr | None = None
    logo_media_id: uuid.UUID | None = Field(
        default=None,
        description="A ready upload of your own with the purpose provider_logo. Null removes the "
        "logo.",
    )


class ProviderUserOut(ResponseModel):
    id: uuid.UUID
    name: str
    email: str
    status: UserStatus


class AdminProviderOut(ProviderProfileOut):
    user: ProviderUserOut
    online_payments: bool = Field(
        default=False,
        description="Travelers pay this provider's new bookings online, while the platform takes "
        "payments. Bookings that exist already stay as they are.",
    )


class OnlinePaymentsChange(RequestModel):
    enabled: bool


class RejectRequest(RequestModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
