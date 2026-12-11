import asyncio
import random
import struct
import time
from io import BytesIO

import pytest
from PIL import Image

from app.core import images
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


def test_malformed_exif_never_breaks_a_good_photo() -> None:
    """Real cameras write bad EXIF. The picture is fine, so the upload must work."""
    exif = Image.Exif()
    exif[0x0112] = 6
    exif[0x010F] = "Maker"
    exif[0x011A] = 72.0
    exif[0x0132] = "2026:01:01 00:00:00"
    good = exif.tobytes()
    rng = random.Random(7)
    for _ in range(400):
        damaged = bytearray(good)
        for _ in range(rng.randint(1, 3)):
            damaged[rng.randrange(6, len(damaged))] = rng.randrange(256)
        out = _open(process_image(image_bytes(exif=bytes(damaged))))
        assert sorted(out.size) == [48, 64]


def test_unexpected_decoder_errors_are_a_bad_file(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_: object, **__: object) -> None:
        raise struct.error("unpack requires a buffer of 4 bytes")

    monkeypatch.setattr(Image, "open", broken)
    with pytest.raises(AppError) as exc:
        process_image(b"x")
    assert exc.value.status_code == 415


async def test_images_are_decoded_one_at_a_time(monkeypatch: pytest.MonkeyPatch) -> None:
    running = peak = 0

    def slow(data: bytes) -> bytes:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        time.sleep(0.02)
        running -= 1
        return data

    monkeypatch.setattr(images, "process_image", slow)
    assert await asyncio.gather(*(images.process_upload(b"x") for _ in range(5))) == [b"x"] * 5
    assert peak == 1


@pytest.mark.parametrize(
    ("fmt", "size"),
    [
        ("JPEG", (8000, 5001)),
        ("PNG", (4001, 4000)),
        ("WEBP", (4001, 4000)),
        ("PNG", (16000, 16000)),
    ],
)
def test_huge_dimensions_are_rejected(fmt: str, size: tuple[int, int]) -> None:
    buffer = BytesIO()
    Image.new("1" if fmt == "PNG" else "L", size).save(buffer, fmt)
    with pytest.raises(AppError) as exc:
        process_image(buffer.getvalue())
    assert (exc.value.status_code, exc.value.code) == (422, "IMAGE_TOO_LARGE")
