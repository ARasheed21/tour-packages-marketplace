from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.contracts.media import MB, PurposeSpec, VariantSpec, Visibility
from app.media_config import MAX_UPLOAD_BYTES, PURPOSES
from app.modules.media.service import clean_filename, variant_key

IMAGE = {
    "name": "photo",
    "kind": "image",
    "content_types": {"image/jpeg"},
    "max_bytes": MB,
    "visibility": Visibility.PUBLIC,
    "variants": (VariantSpec(name="thumb", max_side=320),),
}


def test_the_marketplace_purposes() -> None:
    assert set(PURPOSES) == {
        "tour_photo", "provider_logo", "avatar", "review_photo", "document",
        "payout_proof", "payout_proof_image",
    }  # fmt: skip
    photo = PURPOSES["tour_photo"]
    assert photo.max_bytes == 10 * MB and photo.owner_quota_bytes == 500 * MB
    assert [(v.name, v.max_side) for v in photo.variants] == [
        ("thumb", 320),
        ("medium", 960),
        ("large", 2048),
    ]
    assert {v.crop for v in PURPOSES["avatar"].variants} == {"square"}
    assert PURPOSES["document"].visibility is Visibility.PRIVATE
    assert PURPOSES["document"].variants == ()
    assert photo.unattached_ttl == timedelta(hours=24)
    assert MAX_UPLOAD_BYTES == 10 * MB


@pytest.mark.parametrize(
    "change",
    [
        {"variants": ()},  # an image needs a size
        {"content_types": {"image/svg+xml"}},  # unknown type
        {"content_types": {"application/pdf"}},  # a document type for an image
        {"content_types": set()},
        {"variants": (VariantSpec(name="a", max_side=20), VariantSpec(name="a", max_side=40))},
        {"variants": (VariantSpec(name="file", max_side=20),)},
        {"owner_quota_bytes": MB - 1},  # not even one file fits
        {"kind": "document", "content_types": {"application/pdf"}},  # with variants
        {"max_bytes": 0},
        {"name": "Has Spaces"},
    ],
)
def test_purposes_that_make_no_sense_are_refused(change: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        PurposeSpec.model_validate(IMAGE | change)


def test_a_valid_document_purpose() -> None:
    spec = PurposeSpec.model_validate(
        IMAGE | {"kind": "document", "content_types": {"application/pdf"}, "variants": ()}
    )
    assert spec.kind == "document"


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\me\\photo.jpg", "photo.jpg"),
        ("a\x00b\nc.pdf", "abc.pdf"),
        ("   ", "file"),
        ("...", "file"),
        ("x" * 300 + ".pdf", "x" * 116 + ".pdf"),
    ],
)
def test_file_names_are_cleaned(given: str, kept: str) -> None:
    assert clean_filename(given) == kept


def test_keys_change_with_the_bytes_and_never_hold_the_name() -> None:
    from uuid6 import uuid7

    media_id = uuid7()
    a, b = (
        variant_key(media_id, "thumb", b"a", "webp"),
        variant_key(media_id, "thumb", b"b", "webp"),
    )
    assert a != b and a.startswith(f"m/{media_id}/thumb-") and a.endswith(".webp")
    assert variant_key(media_id, "file", b"a", "pdf").startswith(f"d/{media_id}/")
