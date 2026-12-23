import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints

from app.core.schemas import Name, Password, Phone, RequestModel
from app.modules.users.schemas import UserOut


class TravelerRegister(RequestModel):
    account_type: Literal["traveler"]
    name: Name
    email: EmailStr
    password: Password
    phone: Phone | None = None


class ProviderRegister(RequestModel):
    account_type: Literal["provider"]
    name: Name
    email: EmailStr
    password: Password
    phone: Phone | None = None
    business_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)
    ]
    description: Annotated[str, StringConstraints(max_length=5000)] | None = None
    location: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] | None = None


RegisterRequest = Annotated[
    TravelerRegister | ProviderRegister, Field(discriminator="account_type")
]


class LoginRequest(RequestModel):
    email: EmailStr
    password: Annotated[str, Field(min_length=1, max_length=128)]


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserOut


class ForgotPasswordRequest(RequestModel):
    email: EmailStr


class ResetPasswordRequest(RequestModel):
    token: Annotated[str, Field(min_length=1, max_length=256)]
    new_password: Password


class AcceptedResponse(BaseModel):
    status: Literal["accepted"] = "accepted"


class GoogleCredential(RequestModel):
    # The ID token Google Identity Services handed the page.
    credential: Annotated[str, Field(min_length=20, max_length=4096)]


class GoogleLink(GoogleCredential):
    # Again, although signed in: a borrowed session must not be able to add a way in.
    password: Annotated[str, Field(min_length=1, max_length=128)]


class NonceResponse(BaseModel):
    nonce: str


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    auth_method: Literal["password", "google"]
    created_at: datetime
    last_used_at: datetime
    expires_at: datetime
    user_agent_summary: str | None
    ip_prefix: str | None
    current: bool = False


class SessionList(BaseModel):
    items: list[SessionOut]


class EndedResponse(BaseModel):
    ended: int


class GoogleIdentityOut(BaseModel):
    email: str
    linked_at: datetime
    last_used_at: datetime | None


class IdentitiesOut(BaseModel):
    has_password: bool
    google: GoogleIdentityOut | None
    google_available: bool  # Google sign-in is switched on for this site
