from io import BytesIO

import pytest
from PIL import Image

from app.contracts.media import VariantSpec
from app.core.errors import AppError
from app.core.images import make_variants
from app.media_config import PURPOSES
from tests.helpers import image_bytes

PHOTO = PURPOSES["tour_photo"].variants
AVATAR = PURPOSES["avatar"].variants
GPS_IFD = 0x8825


def _open(data: bytes) -> Image.Image:
    image = Image.open(BytesIO(data))
    image.load()
    return image


def test_each_size_from_one_upload() -> None:
    made = make_variants(image_bytes(size=(4000, 3000)), PHOTO)
    assert made.source_type == "image/jpeg"
    assert {n: (v.width, v.height) for n, v in made.sizes.items()} == {
        "large": (2048, 1536),
        "medium": (960, 720),
        "thumb": (320, 240),
    }
    for variant in made.sizes.values():
        image = _open(variant.data)
        assert image.format == "WEBP"
        assert image.size == (variant.width, variant.height)


def test_small_pictures_are_never_enlarged() -> None:
    made = make_variants(image_bytes("PNG", size=(500, 100)), PHOTO)
    assert made.source_type == "image/png"
    assert {n: (v.width, v.height) for n, v in made.sizes.items()} == {
        "large": (500, 100),
        "medium": (500, 100),
        "thumb": (320, 64),
    }


def test_square_sizes_crop_the_centre() -> None:
    source = Image.new("RGB", (1200, 600), (0, 0, 255))
    source.paste((255, 0, 0), (300, 0, 900, 600))  # red in the middle, blue at the sides
    buffer = BytesIO()
    source.save(buffer, "PNG")
    made = make_variants(buffer.getvalue(), AVATAR)
    thumb = _open(made.sizes["thumb"].data).convert("RGB")
    assert thumb.size == (320, 320)
    red, green, blue = thumb.getpixel((5, 160))  # type: ignore[misc]
    assert red > 200 and blue < 60  # the left edge is from the red middle, not the blue side
    assert (made.sizes["medium"].width, made.sizes["medium"].height) == (600, 600)


def test_metadata_is_dropped_and_the_picture_turned_upright() -> None:
    exif = Image.Exif()
    exif[0x0112] = 6  # rotated: should be shown turned by 90 degrees
    exif.get_ifd(GPS_IFD)[2] = (30.0, 2.0, 0.0)  # latitude
    data = image_bytes(size=(400, 200), exif=exif.tobytes())
    made = make_variants(data, PHOTO)
    for variant in made.sizes.values():
        image = _open(variant.data)
        assert not image.getexif()
        assert "exif" not in image.info and "xmp" not in image.info
    assert (made.sizes["large"].width, made.sizes["large"].height) == (200, 400)


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"not an image", "UNSUPPORTED_MEDIA_TYPE"),
        (b"GIF89a" + b"\0" * 100, "UNSUPPORTED_MEDIA_TYPE"),
        (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "UNSUPPORTED_MEDIA_TYPE"),
    ],
)
def test_what_is_not_a_supported_image(data: bytes, code: str) -> None:
    with pytest.raises(AppError) as caught:
        make_variants(data, PHOTO)
    assert caught.value.code == code


def test_too_many_pixels() -> None:
    with pytest.raises(AppError) as caught:
        make_variants(image_bytes("PNG", size=(5000, 4000)), PHOTO)
    assert caught.value.code == "IMAGE_TOO_LARGE"


def test_at_least_one_size() -> None:
    with pytest.raises(ValueError, match="at least one"):
        make_variants(image_bytes(), [])


def test_quality_is_per_size() -> None:
    buffer = BytesIO()
    Image.effect_noise((1000, 1000), 64).convert("RGB").save(buffer, "PNG")
    data = buffer.getvalue()
    low = make_variants(data, [VariantSpec(name="a", max_side=500, quality=10)])
    high = make_variants(data, [VariantSpec(name="a", max_side=500, quality=95)])
    assert len(low.sizes["a"].data) < len(high.sizes["a"].data)


def _progressive(size: tuple[int, int], extra_scans: int = 0) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", size, (120, 90, 60)).save(buffer, "JPEG", progressive=True)
    data = buffer.getvalue()
    last_scan = data[data.rfind(b"\xff\xda") : -2]
    return data[:-2] + last_scan * extra_scans + data[-2:]


def test_a_normal_progressive_photo_is_fine() -> None:
    assert make_variants(_progressive((3000, 2000)), PHOTO).source_type == "image/jpeg"


def test_a_photo_with_too_many_scans_is_refused() -> None:
    with pytest.raises(AppError) as caught:
        make_variants(_progressive((300, 200), extra_scans=100), PHOTO)
    assert caught.value.code == "UNSUPPORTED_MEDIA_TYPE"


def test_scans_outside_the_picture_do_not_count() -> None:
    data = _progressive((300, 200))
    inside = b"\xff\xda" * 200
    comment = b"\xff\xfe" + (len(inside) + 2).to_bytes(2, "big") + inside
    photo = data[:2] + comment + data[2:] + inside  # in the metadata, and after the end
    assert make_variants(photo, PHOTO).source_type == "image/jpeg"


def test_a_huge_progressive_photo_is_refused() -> None:
    with pytest.raises(AppError) as caught:
        make_variants(_progressive((6000, 4100)), PHOTO)
    assert caught.value.code == "IMAGE_TOO_LARGE"
