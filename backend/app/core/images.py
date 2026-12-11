"""Turn an untrusted upload into a safe image. CPU-bound: call it in a worker thread."""

from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.errors import AppError, UnprocessableError

MAX_PIXELS = 40_000_000
MAX_SIDE = 2048
_FORMATS = ("JPEG", "PNG", "WEBP")


def _unsupported() -> AppError:
    return AppError(
        "UNSUPPORTED_MEDIA_TYPE", "Upload a valid JPEG, PNG or WebP image.", status_code=415
    )


def _too_large() -> AppError:
    return UnprocessableError("IMAGE_TOO_LARGE", "The image has too many pixels (40 MP at most).")


def process_image(data: bytes) -> bytes:
    """Check the content, fix the orientation, shrink, and re-encode as WebP.

    Re-encoding drops all metadata (EXIF, GPS) and anything hidden after the image data."""
    try:
        with Image.open(BytesIO(data), formats=_FORMATS) as source:
            if source.width * source.height > MAX_PIXELS:  # known before decoding any pixels
                raise _too_large()
            source.draft("RGB", (MAX_SIDE, MAX_SIDE))  # lets big JPEGs decode at reduced size
            image = ImageOps.exif_transpose(source)
            image = image.convert("RGBA" if image.has_transparency_data else "RGB")
    except Image.DecompressionBombError as exc:
        raise _too_large() from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise _unsupported() from exc
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    out = BytesIO()
    image.save(out, "WEBP", quality=82)
    return out.getvalue()
