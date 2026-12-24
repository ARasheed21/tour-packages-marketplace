"""What a media item is (M§6). Stdlib and pydantic only, so another project can copy it."""

from datetime import timedelta
from enum import StrEnum
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

MB = 1_048_576

IMAGE_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})
DOCUMENT_TYPES = frozenset({"application/pdf"})
KNOWN_TYPES = IMAGE_TYPES | DOCUMENT_TYPES


class MediaStatus(StrEnum):
    PENDING = "pending"  # the row exists, the file has not arrived
    UPLOADED = "uploaded"  # the file is in quarantine, waiting for the worker
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"  # error_code says why; never served
    DELETED = "deleted"  # waiting for the cleanup job to remove its files and row


class Visibility(StrEnum):
    PUBLIC = "public"  # variants in the public bucket, permanent URLs
    PRIVATE = "private"  # stays in the private bucket, presigned GET links only


class VariantSpec(BaseModel):
    """One size an image is stored in. Never larger than the original."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(pattern=r"^[a-z]{1,20}$")
    max_side: int = Field(ge=16, le=4096)
    quality: int = Field(default=82, ge=1, le=100)
    crop: Literal["fit", "square"] = "fit"


class PurposeSpec(BaseModel):
    """One kind of upload and its rules. A new kind is configuration, not code."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(pattern=r"^[a-z_]{1,40}$")
    kind: Literal["image", "document"]
    content_types: frozenset[str]
    max_bytes: int = Field(gt=0)
    visibility: Visibility
    variants: tuple[VariantSpec, ...] = ()
    owner_quota_bytes: int | None = Field(default=None, gt=0)  # per owner, for this purpose
    unattached_ttl: timedelta = timedelta(hours=24)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if not self.content_types or not self.content_types <= KNOWN_TYPES:
            raise ValueError(f"content_types must be some of {sorted(KNOWN_TYPES)}")
        allowed = IMAGE_TYPES if self.kind == "image" else DOCUMENT_TYPES
        if not self.content_types <= allowed:
            raise ValueError(f"a {self.kind} purpose takes only {sorted(allowed)}")
        if self.kind == "image" and not self.variants:
            raise ValueError("an image purpose needs at least one variant")
        if self.kind == "document" and self.variants:
            raise ValueError("a document purpose has no variants")
        names = [v.name for v in self.variants]
        if len(names) != len(set(names)):
            raise ValueError("variant names must be unique")
        if "file" in names:
            raise ValueError("'file' is the name of a document's link, not of a variant")
        if self.owner_quota_bytes is not None and self.owner_quota_bytes < self.max_bytes:
            raise ValueError("owner_quota_bytes must hold at least one file")
        return self


class MediaView(BaseModel):
    """What other modules and the API see of an item. URLs only once it is ready."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    purpose: str
    status: MediaStatus
    content_type: str | None
    size_bytes: int | None
    width: int | None
    height: int | None
    # {"thumb": ..., "medium": ..., "large": ...} for images, {"file": ...} for documents.
    # Links to private items expire after a few minutes.
    urls: dict[str, str]
    # Why processing failed: unsupported_content, too_many_pixels, too_large, missing_upload,
    # storage_error, processing_stopped or unknown_purpose.
    error_code: str | None
    attached: bool
