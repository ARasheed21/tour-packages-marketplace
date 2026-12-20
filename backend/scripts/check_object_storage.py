"""Check that an S3-compatible service does what the media service relies on (Task M1.1).

    S3_ENDPOINT_URL=... S3_ACCESS_KEY_ID=... S3_SECRET_ACCESS_KEY=... S3_REGION=eu-central-1 \\
    S3_BUCKET=tour-images S3_PRIVATE_BUCKET=media-private \\
    python scripts/check_object_storage.py --origin https://your-website.example

Writes and deletes a few small objects under `check/` in both buckets. Prints one line per
check; exits 1 if any fails. Uses only the settings the API uses, from the environment or .env.
"""

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # allow `python scripts/x.py`

import argparse
import asyncio
import secrets
import sys
from collections.abc import Awaitable, Callable
from datetime import timedelta

import httpx

from app.core.config import Settings
from app.core.storage import S3Storage

Check = Callable[[], Awaitable[str]]


async def run(settings: Settings, origin: str) -> bool:
    if not (settings.s3_bucket and settings.s3_private_bucket):
        sys.exit("Set S3_BUCKET and S3_PRIVATE_BUCKET (and the endpoint and keys).")
    public = S3Storage.from_settings(settings)
    private = S3Storage.from_settings(settings, settings.s3_private_bucket)
    tag = secrets.token_hex(4)
    keys: list[tuple[S3Storage, str]] = []

    async def size_range_enforced() -> str:
        key = f"check/{tag}/upload"
        keys.append((private, key))
        form = private.presign_post(key, "image/jpeg", 1024, timedelta(minutes=5))
        async with httpx.AsyncClient(timeout=30) as http:
            ok = await http.post(
                form.url, data=form.fields, files={"file": ("a.jpg", b"x" * 1000, "image/jpeg")}
            )
            big = await http.post(
                form.url, data=form.fields, files={"file": ("a.jpg", b"x" * 2048, "image/jpeg")}
            )
            wrong = await http.post(
                form.url, data=form.fields, files={"file": ("a.png", b"x" * 10, "image/png")}
            )
        assert ok.status_code in (200, 201, 204), f"1 KB upload refused: {ok.status_code}"
        info = await private.head(key)
        assert info is not None and info.size == 1000, f"after the 1 KB upload: {info}"
        if big.status_code < 400:
            raise AssertionError("2 KB accepted: the size range is NOT enforced (use the fallback)")
        return f"1 KB accepted, 2 KB refused ({big.status_code}), wrong type {wrong.status_code}"

    async def head_and_cache_control() -> str:
        key = f"check/{tag}/cached.webp"
        keys.append((public, key))
        await public.save(key, b"RIFF0000WEBP", content_type="image/webp")
        info = await public.head(key)
        assert info is not None and info.content_type == "image/webp", f"HEAD: {info}"
        async with httpx.AsyncClient(timeout=30) as http:
            served = await http.get(public.url(key))
        assert served.status_code == 200, f"public GET {served.status_code}"
        cache = served.headers.get("cache-control", "")
        note = "kept" if "immutable" in cache else f"NOT kept ({cache or 'none'}); no code change"
        return f"public GET works, HEAD size {info.size}, Cache-Control {note}"

    async def private_is_private() -> str:
        key = f"check/{tag}/secret.pdf"
        keys.append((private, key))
        await private.save(key, b"%PDF-1.4", content_type="application/pdf", cache_control=None)
        async with httpx.AsyncClient(timeout=30) as http:
            plain = await http.get(private.url(key))
            signed = await http.get(private.presign_get(key, timedelta(minutes=5), "a.pdf"))
        assert plain.status_code >= 400, f"plain GET of a private object: {plain.status_code}"
        assert signed.status_code == 200, f"presigned GET {signed.status_code}"
        disposition = signed.headers.get("content-disposition", "none")
        return f"plain GET {plain.status_code}, presigned GET 200 ({disposition})"

    async def cors_preflight() -> str:
        url = private.presign_post(f"check/{tag}/x", "image/jpeg", 10, timedelta(minutes=5)).url
        async with httpx.AsyncClient(timeout=30) as http:
            r = await http.options(
                url,
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type",
                },
            )
        allowed = r.headers.get("access-control-allow-origin")
        assert r.status_code < 400 and allowed in (origin, "*"), (
            f"preflight {r.status_code}, allow-origin {allowed!r}: add the CORS rule"
        )
        return f"preflight from {origin} allowed"

    checks: list[tuple[str, Check]] = [
        ("presigned POST size range", size_range_enforced),
        ("HEAD and Cache-Control", head_and_cache_control),
        ("private bucket", private_is_private),
        ("CORS on the private bucket", cors_preflight),
    ]
    passed = True
    try:
        for name, check in checks:
            try:
                print(f"PASS {name}: {await check()}")
            except Exception as exc:
                passed = False
                print(f"FAIL {name}: {exc}")
    finally:
        for store, key in keys:
            try:
                await store.delete(key)
            except Exception as exc:
                print(f"(could not delete {store.bucket}/{key}: {exc})")
    return passed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--origin", default="http://localhost:5173", help="the website's origin")
    args = parser.parse_args()
    settings = Settings(
        database_url="postgresql://unused@localhost/unused",
        jwt_secret="x" * 32,  # type: ignore[arg-type]
    )
    sys.exit(0 if asyncio.run(run(settings, args.origin)) else 1)


if __name__ == "__main__":
    main()
