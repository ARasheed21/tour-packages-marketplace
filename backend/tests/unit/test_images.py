from io import BytesIO

import pytest
from PIL import Image

from app.core.errors import AppError
from app.core.images import process_image
from tests.helpers import image_bytes


def _open(data: bytes) -> Image.Image:
    return Image.open(BytesIO(data))


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_supported_formats_become_webp(fmt: str) -> None:
    out = _open(process_image(image_bytes(fmt)))
    assert out.format == "WEBP"
    assert out.size == (64, 48)


def test_metadata_is_removed_but_orientation_is_applied() -> None:
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90
    exif[0x010F] = "SecretCameraMaker"
    out = process_image(image_bytes(exif=exif))
    assert _open(out).size == (48, 64)
    assert not dict(_open(out).getexif())
    assert b"SecretCameraMaker" not in out


def test_large_images_are_shrunk() -> None:
    assert _open(process_image(image_bytes(size=(4000, 1000)))).size == (2048, 512)


def test_transparency_is_kept() -> None:
    buffer = BytesIO()
    Image.new("RGBA", (10, 10), (0, 0, 0, 0)).save(buffer, "PNG")
    assert _open(process_image(buffer.getvalue())).mode == "RGBA"


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"just text",
        b"<svg xmlns='http://www.w3.org/2000/svg'><script/></svg>",
        image_bytes("GIF"),
        image_bytes(size=(600, 600))[:900],
        image_bytes("PNG", size=(600, 600))[:200],
    ],
)
def test_unsupported_or_broken_files(data: bytes) -> None:
    with pytest.raises(AppError) as exc:
        process_image(data)
    assert (exc.value.status_code, exc.value.code) == (415, "UNSUPPORTED_MEDIA_TYPE")


@pytest.mark.parametrize("size", [(8000, 5001), (16000, 16000)])
def test_huge_dimensions_are_rejected(size: tuple[int, int]) -> None:
    buffer = BytesIO()
    Image.new("1", size).save(buffer, "PNG")
    with pytest.raises(AppError) as exc:
        process_image(buffer.getvalue())
    assert (exc.value.status_code, exc.value.code) == (422, "IMAGE_TOO_LARGE")
