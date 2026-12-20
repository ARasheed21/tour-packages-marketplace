import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from app.core.schemas import RequestModel, reject_nul


def _lower(value: str) -> str:
    return value.lower()


class UploadCreate(RequestModel):
    purpose: Annotated[
        str,
        StringConstraints(pattern=r"^[a-z_]{1,40}$"),
        Field(description="The kind of upload, such as `tour_photo`."),
    ]
    filename: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=255),
        AfterValidator(reject_nul),
        Field(description="The file's name on the user's device. Only kept for documents."),
    ]
    content_type: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=3, max_length=100),
        AfterValidator(_lower),
        Field(description="The file's type, such as `image/jpeg`. Checked again by content."),
    ]
    size_bytes: Annotated[int, Field(ge=1, le=1_073_741_824, description="Exact size in bytes.")]


class UploadTarget(BaseModel):
    mode: Literal["direct", "proxy"]
    method: Literal["POST", "PUT"] = Field(
        description="`POST`: send a multipart form with every entry of `fields`, then the file "
        "as `file`, to `url` (the bucket). `PUT`: send the raw file as the body to `url` "
        "(this API), with the access token."
    )
    url: str
    fields: dict[str, str]
    expires_at: datetime


class UploadOut(BaseModel):
    media_id: uuid.UUID
    upload: UploadTarget
