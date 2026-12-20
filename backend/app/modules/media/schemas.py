import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from app.contracts.media import MediaStatus, Visibility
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


RemovalReason = Literal[
    "inappropriate", "copyright", "personal_data", "poor_quality", "owner_request", "other"
]


class MediaRemove(RequestModel):
    reason_code: RemovalReason = Field(
        description="Why, for the audit log: `inappropriate`, `copyright`, `personal_data`, "
        "`poor_quality`, `owner_request` or `other`."
    )


class PurposeUsage(BaseModel):
    purpose: str
    count: int = Field(description="Items that are not deleted.")
    bytes: int = Field(description="What they take in storage, every size together.")
    failed: int = Field(description="Items whose processing failed. Removed after a day.")
    without_sizes: int = Field(
        description="Photos from before the media service that still have only their large "
        "size. The media_backfill job makes the others."
    )


class MediaUsage(BaseModel):
    used_bytes: int
    budget_bytes: int = Field(description="The free storage of the bucket.")
    used_percent: float
    purposes: list[PurposeUsage]


class AdminMediaOut(BaseModel):
    id: uuid.UUID
    owner_id: uuid.UUID
    purpose: str
    visibility: Visibility
    status: MediaStatus
    content_type: str | None
    size_bytes: int | None
    width: int | None
    height: int | None
    attached_type: str | None
    attached_id: uuid.UUID | None
    error_code: str | None = Field(description="Why processing failed, for failed items.")
    preview_url: str | None = Field(description="The smallest size of a ready public image.")
    created_at: datetime
