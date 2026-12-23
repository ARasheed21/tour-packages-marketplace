"""The marketplace's kinds of upload (M§6). Each one's rules live here, not in code."""

from app.contracts.media import (
    DOCUMENT_TYPES,
    IMAGE_TYPES,
    MB,
    PurposeSpec,
    VariantSpec,
    Visibility,
)

THUMB = VariantSpec(name="thumb", max_side=320)
MEDIUM = VariantSpec(name="medium", max_side=960)
LARGE = VariantSpec(name="large", max_side=2048)
SQUARE_THUMB = VariantSpec(name="thumb", max_side=320, crop="square")
SQUARE_MEDIUM = VariantSpec(name="medium", max_side=960, crop="square")

PURPOSES: dict[str, PurposeSpec] = {
    spec.name: spec
    for spec in (
        PurposeSpec(
            name="tour_photo",
            kind="image",
            content_types=IMAGE_TYPES,
            max_bytes=10 * MB,
            visibility=Visibility.PUBLIC,
            variants=(THUMB, MEDIUM, LARGE),
            owner_quota_bytes=500 * MB,
        ),
        PurposeSpec(
            name="provider_logo",
            kind="image",
            content_types=IMAGE_TYPES,
            max_bytes=5 * MB,
            visibility=Visibility.PUBLIC,
            variants=(SQUARE_THUMB, SQUARE_MEDIUM),
            owner_quota_bytes=10 * MB,
        ),
        PurposeSpec(
            name="avatar",
            kind="image",
            content_types=IMAGE_TYPES,
            max_bytes=5 * MB,
            visibility=Visibility.PUBLIC,
            variants=(SQUARE_THUMB, SQUARE_MEDIUM),
            owner_quota_bytes=10 * MB,
        ),
        PurposeSpec(
            name="review_photo",
            kind="image",
            content_types=IMAGE_TYPES,
            max_bytes=10 * MB,
            visibility=Visibility.PUBLIC,
            variants=(THUMB, MEDIUM, LARGE),
            owner_quota_bytes=50 * MB,
        ),
        PurposeSpec(
            name="document",
            kind="document",
            content_types=DOCUMENT_TYPES,
            max_bytes=5 * MB,
            visibility=Visibility.PRIVATE,
            owner_quota_bytes=25 * MB,
        ),
        # The bank's confirmation of a payout, from an admin: a file, or a picture of the screen.
        PurposeSpec(
            name="payout_proof",
            kind="document",
            content_types=DOCUMENT_TYPES,
            max_bytes=5 * MB,
            visibility=Visibility.PRIVATE,
        ),
        PurposeSpec(
            name="payout_proof_image",
            kind="image",
            content_types=IMAGE_TYPES,
            max_bytes=10 * MB,
            visibility=Visibility.PRIVATE,
            variants=(LARGE,),
        ),
    )
}

# The largest file any purpose takes: the body limit of the proxy upload route.
MAX_UPLOAD_BYTES = max(spec.max_bytes for spec in PURPOSES.values())

# The admin Media page shows usage against this: Neon's free object storage.
STORAGE_BUDGET_BYTES = 5 * 1024 * MB
