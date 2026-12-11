from typing import Annotated, Literal

from pydantic import BaseModel, EmailStr, Field, StringConstraints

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
