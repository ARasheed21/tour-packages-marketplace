from typing import Annotated, Literal

from pydantic import EmailStr, Field, StringConstraints

from app.core.schemas import Name, Password, Phone, RequestModel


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
