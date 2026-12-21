import ipaddress
import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StringConstraints, field_validator

from app.core.schemas import RequestModel, ResponseModel


class BlockCreate(RequestModel):
    network: Annotated[
        str,
        Field(
            max_length=64,
            description="An address (203.0.113.7) or a network (203.0.113.0/24, 2001:db8::/48).",
        ),
    ]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    expires_at: AwareDatetime | None = Field(
        default=None, description="When the block ends by itself. None: until removed."
    )

    @field_validator("network")
    @classmethod
    def _network(cls, value: str) -> str:
        try:
            return str(ipaddress.ip_network(value.strip(), strict=False))
        except ValueError:
            raise ValueError("not an address or a network") from None


class BlockOut(ResponseModel):
    id: uuid.UUID
    network: str
    reason: str
    created_by: uuid.UUID | None
    created_at: datetime
    expires_at: datetime | None

    @field_validator("network", mode="before")
    @classmethod
    def _as_text(cls, value: object) -> str:
        return str(value)  # the database hands back an ip_network


class BlockList(ResponseModel):
    items: list[BlockOut]


class EdgeConfig(ResponseModel):
    """For the website's server (frontend/worker/edge/blocks.ts)."""

    version: str
    blocks: list[str]


# What an API key may do (GW§7.5). Routes name the scope they need.
ApiScope = Literal["jobs:run", "metrics:read", "edge:config"]


class ApiKeyCreate(RequestModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    scopes: Annotated[list[ApiScope], Field(min_length=1, max_length=10)]
    expires_in_days: Annotated[int, Field(ge=1, le=3650)] | None = Field(
        default=None, description="Days until the key stops working. None: until revoked."
    )
    rate_per_minute: Annotated[int, Field(ge=1, le=10_000)] | None = Field(
        default=None, description="Requests a minute this key may make, on top of the defaults."
    )


class ApiKeyOut(ResponseModel):
    id: uuid.UUID
    name: str
    prefix: str
    scopes: list[str]
    rate_per_minute: int | None
    created_by: uuid.UUID | None
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime | None
    revoked_at: datetime | None


class ApiKeyCreated(ApiKeyOut):
    key: str = Field(description="The whole key. Shown this once; only a hash is kept.")


class ApiKeyList(ResponseModel):
    items: list[ApiKeyOut]
