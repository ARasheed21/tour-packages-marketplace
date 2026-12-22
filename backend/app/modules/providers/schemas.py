import uuid
from datetime import datetime
from typing import Annotated

from pydantic import EmailStr, Field, HttpUrl, StringConstraints, UrlConstraints

from app.core.schemas import PatchModel, Phone, RequestModel, ResponseModel
from app.modules.users.models import ApprovalStatus, UserStatus

BusinessName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)
]
HttpsUrl = Annotated[HttpUrl, UrlConstraints(allowed_schemes=["https"], max_length=1024)]


class ProviderProfileOut(ResponseModel):
    id: uuid.UUID
    business_name: str
    description: str | None
    phone: str | None
    location: str | None
    contact_email: str | None
    logo_url: str | None
    approval_status: ApprovalStatus
    rejection_reason: str | None
    created_at: datetime
    updated_at: datetime


class ProviderProfileUpdate(PatchModel):
    NULLABLE = frozenset({"description", "phone", "location", "contact_email", "logo_url"})

    business_name: BusinessName | None = None
    description: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)] | None
    ) = None
    phone: Phone | None = None
    location: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] | None = None
    contact_email: EmailStr | None = None
    logo_url: HttpsUrl | None = None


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
