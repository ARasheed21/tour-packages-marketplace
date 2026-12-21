import ipaddress
import uuid
from datetime import datetime
from typing import Annotated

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
