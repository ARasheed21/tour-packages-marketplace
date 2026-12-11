"""Turn an untrusted upload into a safe image."""

import asyncio
import warnings
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

import structlog
from PIL import Image, UnidentifiedImageError

from app.core.errors import AppError, UnprocessableError

log = structlog.get_logger()

MAX_SIDE = 2048
# Big JPEGs decode at reduced size, so they may have more pixels. PNG and WebP decode in full.
MAX_PIXELS = {"JPEG": 40_000_000, "PNG": 16_000_000, "WEBP": 16_000_000}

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
        "The image has too many pixels: at most 40 megapixels for JPEG, 16 for PNG and WebP.",
    )


def _orientation(source: Image.Image) -> Image.Transpose | None:
    """How to turn the picture upright. Cameras write broken EXIF, so never trust it to parse."""
    try:
        return _ORIENTATIONS.get(source.getexif().get(_ORIENTATION_TAG, 1))
    except Exception:
        return None


def _convert(data: bytes) -> bytes:
    with Image.open(BytesIO(data), formats=tuple(MAX_PIXELS)) as source:
        if source.width * source.height > MAX_PIXELS[source.format or "PNG"]:
            raise _too_large()  # known from the header, before decoding any pixels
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


def process_image(data: bytes) -> bytes:
    """Check the content, fix the orientation, shrink, and re-encode as WebP.

    Re-encoding drops all metadata (EXIF, GPS) and anything hidden after the image data."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # Pillow warns about sloppy EXIF and big images
            return _convert(data)
    except AppError:
        raise
    except Image.DecompressionBombError as exc:
        raise _too_large() from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise _unsupported() from exc
    except Exception as exc:  # decoders fail in many ways on hostile input
        log.warning("image_decode_failed", error=type(exc).__name__)
        raise _unsupported() from exc


async def process_upload(data: bytes) -> bytes:
    """process_image() without blocking the event loop, one image at a time."""
    return await asyncio.get_running_loop().run_in_executor(_worker, process_image, data)
