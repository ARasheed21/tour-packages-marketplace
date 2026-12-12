"""Where uploaded files live. Services depend on the protocol, never on a concrete store."""

import asyncio
import mimetypes
import os
import secrets
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Protocol

import structlog
from fastapi import Depends, Request

from app.core.config import Settings

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

log = structlog.get_logger()

# Python 3.12 doesn't know WebP, and with `nosniff` browsers refuse a wrongly typed image.
mimetypes.add_type("image/webp", ".webp")


class Storage(Protocol):
    async def save(self, key: str, data: bytes) -> None: ...

    async def delete(self, key: str) -> None: ...

    def url(self, key: str) -> str: ...


class LocalStorage:
    """Files on local disk, served by the API itself. For development and tests."""

    def __init__(self, root: str, base_url: str) -> None:
        self.root = Path(root)
        self.base_url = base_url.rstrip("/")

    async def save(self, key: str, data: bytes) -> None:
        await asyncio.to_thread(self._write, self.root / key, data)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread((self.root / key).unlink, missing_ok=True)

    def url(self, key: str) -> str:
        return f"{self.base_url}/{key}"

    @staticmethod
    def _write(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write next to the target and swap it in, so nobody ever sees half a file.
        partial = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
        try:
            partial.write_bytes(data)
            os.replace(partial, path)
        except BaseException:
            partial.unlink(missing_ok=True)
            raise


class S3Storage:
    """Files in an S3-compatible bucket that anyone can read, and only this API can write."""

    def __init__(self, client: "S3Client", bucket: str, public_url: str) -> None:
        self.client = client
        self.bucket = bucket
        self.public_url = public_url.rstrip("/")

    @classmethod
    def from_settings(cls, settings: Settings) -> "S3Storage":
        # Imported here because boto3 needs tens of megabytes, also where no bucket is used.
        import boto3
        from botocore.config import Config

        assert settings.s3_bucket and settings.s3_endpoint_url  # Settings checks that these and
        assert settings.s3_access_key_id and settings.s3_secret_access_key  # the keys go together
        client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key_id.get_secret_value(),
            aws_secret_access_key=settings.s3_secret_access_key.get_secret_value(),
            config=Config(
                connect_timeout=5,
                read_timeout=15,
                retries={"total_max_attempts": 3, "mode": "standard"},
                s3={"addressing_style": "path"},
                # Newer checksum headers are not understood by every S3-compatible service.
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )
        default_url = f"{settings.s3_endpoint_url.rstrip('/')}/{settings.s3_bucket}"
        return cls(client, settings.s3_bucket, settings.s3_public_url or default_url)

    async def save(self, key: str, data: bytes) -> None:
        await asyncio.to_thread(
            self.client.put_object,
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType=mimetypes.guess_type(key)[0] or "application/octet-stream",
            # Keys are random and never reused, so a file never changes.
            CacheControl="public, max-age=31536000, immutable",
        )

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self.client.delete_object, Bucket=self.bucket, Key=key)

    def url(self, key: str) -> str:
        return f"{self.public_url}/{key}"


def create_storage(settings: Settings) -> Storage:
    if settings.s3_bucket:
        return S3Storage.from_settings(settings)
    return LocalStorage(settings.media_root, settings.media_base_url)


async def delete_files(storage: Storage, keys: Iterable[str]) -> None:
    """Clean up files whose database rows are gone. A leftover file is only logged."""
    for key in keys:
        try:
            await storage.delete(key)
        except Exception as exc:
            log.warning("storage_delete_failed", key=key, exc_info=exc)


def get_storage(request: Request) -> Storage:
    storage: Storage = request.app.state.storage
    return storage


StorageDep = Annotated[Storage, Depends(get_storage)]
