"""Turn an untrusted upload into a safe image."""

import asyncio
import math
import re
import warnings
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from io import BytesIO
from typing import Literal, Protocol

import structlog
from PIL import Image, UnidentifiedImageError

from app.core.errors import AppError, UnprocessableError

log = structlog.get_logger()

MAX_SIDE = 2048
# Big JPEGs decode at reduced size, so they may have more pixels. PNG and WebP decode in full.
MAX_PIXELS = {"JPEG": 40_000_000, "PNG": 16_000_000, "WEBP": 16_000_000}

# A progressive JPEG is stored in scans, and can't be decoded at reduced size without keeping all
# of it in memory. Each scan goes over the whole picture again, and an empty one takes only a few
# bytes. Real files have about 10.
MAX_PROGRESSIVE_PIXELS = 24_000_000
MAX_SCANS = 64

_ORIENTATION_TAG = 0x0112
_ORIENTATIONS = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}

# One image at a time per process: decoding is the most memory-hungry thing this API does.
_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="images")


def _unsupported() -> AppError:
    return AppError(
        "UNSUPPORTED_MEDIA_TYPE", "Upload a valid JPEG, PNG or WebP image.", status_code=415
    )


def _too_large() -> AppError:
    return UnprocessableError(
        "IMAGE_TOO_LARGE",
        "The image has too many pixels: at most 40 megapixels for JPEG (24 if "
        "progressive), 16 for PNG and WebP.",
    )


_MARKER = re.compile(rb"\xff+([^\x00\xff])")
_SOS, _EOI = 0xDA, 0xD9
_WITHOUT_LENGTH = frozenset({0x01, *range(0xD0, 0xD9)})  # TEM, RST0 to RST7, SOI


def _scans(data: bytes) -> int:
    """How many scans a JPEG has, up to one past the limit. Follows the segments as a decoder
    does, so a thumbnail inside the metadata or a video after the end doesn't count."""
    found, at = 0, 2
    while found <= MAX_SCANS and (match := _MARKER.search(data, at)) is not None:
        marker, at = match[1][0], match.end()
        if marker == _EOI:
            break
        if marker in _WITHOUT_LENGTH:
            continue
        found += marker == _SOS
        at += max(2, int.from_bytes(data[at : at + 2], "big"))
    return found


def _check_cost(source: Image.Image, data: bytes) -> None:
    """Refuse what would take too long or too much memory, before decoding any pixels."""
    pixels = source.width * source.height
    if pixels > MAX_PIXELS[source.format or "PNG"]:
        raise _too_large()
    if source.format != "JPEG":
        return
    if source.info.get("progressive") and pixels > MAX_PROGRESSIVE_PIXELS:
        raise _too_large()
    if _scans(data) > MAX_SCANS:
        raise _unsupported()


def _orientation(source: Image.Image) -> Image.Transpose | None:
    """How to turn the picture upright. Cameras write broken EXIF, so never trust it to parse."""
    try:
        return _ORIENTATIONS.get(source.getexif().get(_ORIENTATION_TAG, 1))
    except Exception:
        return None


def _convert(data: bytes) -> bytes:
    with Image.open(BytesIO(data), formats=tuple(MAX_PIXELS)) as source:
        _check_cost(source, data)
        turn = _orientation(source)
        source.draft("RGB", (MAX_SIDE, MAX_SIDE))
        mode = "RGBA" if source.has_transparency_data else "RGB"
        # Shrink as early as possible, but palettes and the like only resize well as RGB(A).
        image = source if source.mode in ("RGB", "RGBA") else source.convert(mode)
        image.thumbnail((MAX_SIDE, MAX_SIDE))
        if image.mode != mode:
            image = image.convert(mode)
        if turn is not None:
            image = image.transpose(turn)
        out = BytesIO()
        image.save(out, "WEBP", quality=82, exif=b"", icc_profile=b"", xmp=b"")
        return out.getvalue()


class Size(Protocol):
    """One size to make (app.contracts.media.VariantSpec fits)."""

    @property
    def name(self) -> str: ...
    @property
    def max_side(self) -> int: ...
    @property
    def quality(self) -> int: ...
    @property
    def crop(self) -> Literal["fit", "square"]: ...


@dataclass(frozen=True)
class Variant:
    data: bytes
    width: int
    height: int


@dataclass(frozen=True)
class Variants:
    source_type: str  # what the upload really was, such as "image/jpeg"
    sizes: dict[str, Variant]


_TYPES = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}


def _square(image: Image.Image) -> Image.Image:
    side = min(image.size)
    left, top = (image.width - side) // 2, (image.height - side) // 2
    return image.crop((left, top, left + side, top + side))


def _working_size(size: tuple[int, int], sizes: Sequence[Size]) -> tuple[int, int]:
    """The smallest picture every size can still be made from: its long side for `fit`, its
    short side for `square`."""
    width, height = size
    scale = 0.0
    for s in sizes:
        side = max(width, height) if s.crop == "fit" else min(width, height)
        scale = max(scale, s.max_side / side)
    scale = min(scale, 1.0)
    return max(1, math.ceil(width * scale)), max(1, math.ceil(height * scale))


def _make_variants(data: bytes, sizes: Sequence[Size]) -> Variants:
    with Image.open(BytesIO(data), formats=tuple(MAX_PIXELS)) as source:
        _check_cost(source, data)
        source_type = _TYPES[source.format or "PNG"]
        turn = _orientation(source)
        box = _working_size(source.size, sizes)
        source.draft("RGB", box)
        mode = "RGBA" if source.has_transparency_data else "RGB"
        image = source if source.mode in ("RGB", "RGBA") else source.convert(mode)
        image.thumbnail(box)  # decodes once, no bigger than the largest size needs
        if image.mode != mode:
            image = image.convert(mode)
        if turn is not None:
            image = image.transpose(turn)
        made: dict[str, Variant] = {}
        # Largest first: each smaller size is made from the one before it, which is faster.
        current = image
        for size in sorted(sizes, key=lambda s: s.max_side, reverse=True):
            picture = _square(image) if size.crop == "square" else current
            picture = picture.copy()
            picture.thumbnail((size.max_side, size.max_side))  # never enlarges
            if size.crop == "fit":
                current = picture
            out = BytesIO()
            picture.save(out, "WEBP", quality=size.quality, exif=b"", icc_profile=b"", xmp=b"")
            made[size.name] = Variant(out.getvalue(), picture.width, picture.height)
        return Variants(source_type, made)


def make_variants(data: bytes, sizes: Sequence[Size]) -> Variants:
    """Check the content and make each size as WebP, in one decode, with all metadata dropped.

    Same checks and errors as process_image()."""
    if not sizes:
        raise ValueError("make_variants needs at least one size")
    return _safely(lambda: _make_variants(data, sizes))


def _probe(data: bytes) -> tuple[int, int]:
    with Image.open(BytesIO(data), formats=tuple(MAX_PIXELS)) as source:
        return source.size


def probe(data: bytes) -> tuple[int, int]:
    """Width and height from the header alone, without decoding the pixels. Same errors as
    process_image() for a file that is not an image."""
    return _safely(lambda: _probe(data))


def _safely[T](work: Callable[[], T]) -> T:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # Pillow warns about sloppy EXIF and big images
            return work()
    except AppError:
        raise
    except Image.DecompressionBombError as exc:
        raise _too_large() from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise _unsupported() from exc
    except Exception as exc:  # decoders fail in many ways on hostile input
        log.warning("image_decode_failed", error=type(exc).__name__)
        raise _unsupported() from exc


async def make_variants_async(data: bytes, sizes: Sequence[Size]) -> Variants:
    """make_variants() without blocking the event loop, one image at a time per process."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_worker, make_variants, data, sizes)


def process_image(data: bytes) -> bytes:
    """Check the content, fix the orientation, shrink, and re-encode as WebP.

    Re-encoding drops all metadata (EXIF, GPS) and anything hidden after the image data."""
    return _safely(lambda: _convert(data))


async def process_upload(data: bytes) -> bytes:
    """process_image() without blocking the event loop, one image at a time."""
    return await asyncio.get_running_loop().run_in_executor(_worker, process_image, data)
