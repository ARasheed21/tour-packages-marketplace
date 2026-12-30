"""Where uploaded files live. Services depend on the protocol, never on a concrete store.

Two stores: the public one (anyone can read a file by its URL) and the private one (raw
uploads waiting to be checked, and private files, read only through short-lived links)."""

import asyncio
import hashlib
import hmac
import mimetypes
import os
import secrets
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Protocol, TypeVar
from urllib.parse import quote, urlencode

import structlog
from fastapi import Depends, Request
from starlette.responses import FileResponse, Response

from app.core.config import Settings
from app.gateway import GatewayMetrics
from app.gateway.tracing import SpanKind, failed, span

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

log = structlog.get_logger()

T = TypeVar("T")

# Python 3.12 doesn't know WebP, and with `nosniff` browsers refuse a wrongly typed image.
mimetypes.add_type("image/webp", ".webp")

IMMUTABLE = "public, max-age=31536000, immutable"


class ObjectTooLargeError(Exception):
    """The stored object is larger than the caller is willing to read."""


class ObjectMissingError(Exception):
    """There is no object under this key."""


@dataclass(frozen=True)
class ObjectInfo:
    size: int
    content_type: str | None


@dataclass(frozen=True)
class StoredObject:
    """One entry of a listing."""

    key: str
    size: int
    modified: datetime


@dataclass(frozen=True)
class PresignedUpload:
    """A form the browser posts the file to, straight into the bucket."""

    url: str
    fields: dict[str, str] = field(default_factory=dict)
    expires_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class Storage(Protocol):
    async def save(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str | None = None,
        cache_control: str | None = IMMUTABLE,
        content_disposition: str | None = None,
    ) -> None: ...

    async def delete(self, key: str) -> None: ...

    def url(self, key: str) -> str: ...

    async def head(self, key: str) -> ObjectInfo | None: ...

    async def get(self, key: str, max_bytes: int) -> bytes:
        """The whole object. ObjectMissingError, or ObjectTooLargeError over max_bytes."""
        ...

    def presign_post(
        self, key: str, content_type: str, max_bytes: int, expires: timedelta
    ) -> PresignedUpload: ...

    def presign_get(self, key: str, expires: timedelta, filename: str | None = None) -> str: ...

    async def list_objects(self, prefix: str, limit: int) -> list[StoredObject]:
        """Up to `limit` objects whose keys start with `prefix`, in key order."""
        ...


def attachment(filename: str | None) -> str:
    """A Content-Disposition that downloads the file under a safe name."""
    name = filename or "file"
    ascii_name = "".join(
        c if c.isascii() and c.isprintable() and c not in '"\\' else "_" for c in name
    )
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name, safe='')}"


class LocalStorage:
    """Files on local disk, served by the API itself. For development and tests.

    With a `secret`, the store is private: its files are only served through presign_get()
    links that the /media-private route checks."""

    def __init__(self, root: str, base_url: str, secret: bytes | None = None) -> None:
        self.root = Path(root)
        self.base_url = base_url.rstrip("/")
        self.secret = secret

    async def save(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str | None = None,
        cache_control: str | None = IMMUTABLE,
        content_disposition: str | None = None,
    ) -> None:
        await asyncio.to_thread(self._write, self._path(key), data)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._path(key).unlink, missing_ok=True)

    def url(self, key: str) -> str:
        return f"{self.base_url}/{key}"

    async def head(self, key: str) -> ObjectInfo | None:
        path = self._path(key)
        try:
            size = (await asyncio.to_thread(path.stat)).st_size
        except FileNotFoundError:
            return None
        return ObjectInfo(size, mimetypes.guess_type(key)[0])

    async def get(self, key: str, max_bytes: int) -> bytes:
        info = await self.head(key)
        if info is None:
            raise ObjectMissingError(key)
        if info.size > max_bytes:
            raise ObjectTooLargeError(key)
        try:
            return await asyncio.to_thread(self._path(key).read_bytes)
        except FileNotFoundError:
            raise ObjectMissingError(key) from None

    def presign_post(
        self, key: str, content_type: str, max_bytes: int, expires: timedelta
    ) -> PresignedUpload:
        raise NotImplementedError("Local disk takes uploads through the API (proxy mode).")

    def presign_get(self, key: str, expires: timedelta, filename: str | None = None) -> str:
        if self.secret is None:
            return self.url(key)
        params = {"exp": str(int(time.time() + expires.total_seconds()))}
        if filename:
            params["name"] = filename
        params["sig"] = self._signature(key, params)
        return f"{self.url(key)}?{urlencode(params)}"

    async def list_objects(self, prefix: str, limit: int) -> list[StoredObject]:
        return await asyncio.to_thread(self._list_objects, prefix, limit)

    def _list_objects(self, prefix: str, limit: int) -> list[StoredObject]:
        root = self.root.resolve()
        if not root.is_dir():
            return []
        found: list[StoredObject] = []
        for path in sorted(root.rglob("*")):
            key = path.relative_to(root).as_posix()
            # Half-written files (see _write) are not objects yet.
            if not path.is_file() or path.name.startswith(".") or not key.startswith(prefix):
                continue
            stat = path.stat()
            found.append(
                StoredObject(key, stat.st_size, datetime.fromtimestamp(stat.st_mtime, UTC))
            )
            if len(found) >= limit:
                break
        return found

    def check(self, key: str, params: dict[str, str]) -> bool:
        """Whether a presign_get() link is genuine and not expired."""
        if self.secret is None or not params.get("exp", "").isdigit():
            return False
        signed = {k: v for k, v in params.items() if k in ("exp", "name")}
        good = hmac.compare_digest(params.get("sig", ""), self._signature(key, signed))
        return good and int(params["exp"]) >= time.time()

    def _signature(self, key: str, params: dict[str, str]) -> str:
        assert self.secret is not None
        message = "\n".join([key, params["exp"], params.get("name", "")]).encode()
        return hmac.new(self.secret, message, hashlib.sha256).hexdigest()

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root.resolve()):
            raise ValueError("key leaves the storage root")
        return path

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


def _s3_client(settings: Settings) -> "S3Client":
    # Imported here because boto3 needs tens of megabytes, also where no bucket is used.
    import boto3
    from botocore.config import Config

    assert settings.s3_endpoint_url  # Settings checks that these and
    assert settings.s3_access_key_id and settings.s3_secret_access_key  # the keys go together
    return boto3.client(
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


def _outcome(exc: Exception) -> str:
    from botocore.exceptions import ClientError, ConnectTimeoutError, ReadTimeoutError

    if isinstance(exc, (ConnectTimeoutError, ReadTimeoutError)):
        return "timeout"
    if isinstance(exc, ClientError):  # it answered; "missing" is such an answer
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 500)
        return "refused" if status < 500 else "error"
    return "error"


def _is_missing(exc: Exception) -> bool:
    from botocore.exceptions import ClientError

    code = exc.response.get("Error", {}).get("Code") if isinstance(exc, ClientError) else None
    return code in ("404", "NoSuchKey", "NotFound")


def is_down(exc: Exception) -> bool:
    """The bucket doesn't answer, or not now. A refusal is something else: it stays one until a
    person changes a key or a setting."""
    from botocore.exceptions import ClientError, HTTPClientError
    from botocore.exceptions import ConnectionError as NotConnected

    if isinstance(exc, ClientError):
        return _outcome(exc) == "error"
    return isinstance(exc, (OSError, HTTPClientError, NotConnected))


# Calls at once. When the bucket is silent, each one keeps its thread for up to 45 seconds.
STORAGE_THREADS = 8


class S3Storage:
    """Files in an S3-compatible bucket that only this API can write. In the public bucket
    anyone can read them; the private one serves them only through presigned links."""

    def __init__(
        self,
        client: "S3Client",
        bucket: str,
        public_url: str,
        metrics: GatewayMetrics | None = None,
    ) -> None:
        self.client = client
        self.metrics = metrics
        self.bucket = bucket
        self.public_url = public_url.rstrip("/")
        # Not the threads that everybody shares: finding the address of the database needs them.
        self._threads = ThreadPoolExecutor(STORAGE_THREADS, f"storage-{bucket}")

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        bucket: str | None = None,
        metrics: GatewayMetrics | None = None,
    ) -> "S3Storage":
        bucket = bucket or settings.s3_bucket
        assert bucket and settings.s3_endpoint_url
        default_url = f"{settings.s3_endpoint_url.rstrip('/')}/{bucket}"
        public_url = settings.s3_public_url if bucket == settings.s3_bucket else None
        return cls(_s3_client(settings), bucket, public_url or default_url, metrics)

    async def _call(self, call: Callable[..., T], *args: Any, **params: Any) -> T:
        """One call to the bucket, in a thread, measured like every other outside service."""
        started = time.perf_counter()
        outcome = "error"
        try:
            with span(f"{call.__name__} storage", kind=SpanKind.CLIENT) as current:
                try:
                    work = partial(copy_context().run, call, *args, **params)
                    result = await asyncio.get_running_loop().run_in_executor(self._threads, work)
                except Exception as exc:
                    outcome = _outcome(exc)
                    if not _is_missing(exc):  # that is an answer, such as to `head`
                        failed(current, type(exc).__name__)
                    problem = exc
                else:
                    outcome = "ok"
                    return result
            raise problem
        finally:
            if self.metrics is not None:
                self.metrics.outbound("storage", outcome, time.perf_counter() - started)

    async def save(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str | None = None,
        cache_control: str | None = IMMUTABLE,
        content_disposition: str | None = None,
    ) -> None:
        extra: dict[str, Any] = {
            "ContentType": content_type
            or mimetypes.guess_type(key)[0]
            or "application/octet-stream"
        }
        if cache_control:
            extra["CacheControl"] = cache_control  # keys are random and never reused
        if content_disposition:
            extra["ContentDisposition"] = content_disposition
        await self._call(self.client.put_object, Bucket=self.bucket, Key=key, Body=data, **extra)

    async def delete(self, key: str) -> None:
        await self._call(self.client.delete_object, Bucket=self.bucket, Key=key)

    def url(self, key: str) -> str:
        return f"{self.public_url}/{key}"

    async def head(self, key: str) -> ObjectInfo | None:
        try:
            found = await self._call(self.client.head_object, Bucket=self.bucket, Key=key)
        except Exception as exc:
            if _is_missing(exc):
                return None
            raise
        return ObjectInfo(found["ContentLength"], found.get("ContentType"))

    async def get(self, key: str, max_bytes: int) -> bytes:
        try:
            found = await self._call(self.client.get_object, Bucket=self.bucket, Key=key)
        except Exception as exc:
            if _is_missing(exc):
                raise ObjectMissingError(key) from None
            raise
        body = found["Body"]
        try:
            if found["ContentLength"] > max_bytes:
                raise ObjectTooLargeError(key)
            data = await self._call(body.read, max_bytes + 1)
        finally:
            body.close()
        if len(data) > max_bytes:
            raise ObjectTooLargeError(key)
        return data

    def presign_post(
        self, key: str, content_type: str, max_bytes: int, expires: timedelta
    ) -> PresignedUpload:
        # The policy makes the bucket itself refuse another type or a bigger file.
        form = self.client.generate_presigned_post(
            Bucket=self.bucket,
            Key=key,
            Fields={"Content-Type": content_type},
            Conditions=[{"Content-Type": content_type}, ["content-length-range", 1, max_bytes]],
            ExpiresIn=int(expires.total_seconds()),
        )
        return PresignedUpload(form["url"], dict(form["fields"]), datetime.now(UTC) + expires)

    def presign_get(self, key: str, expires: timedelta, filename: str | None = None) -> str:
        params: dict[str, str] = {"Bucket": self.bucket, "Key": key}
        if filename is not None:
            params["ResponseContentDisposition"] = attachment(filename)
        return self.client.generate_presigned_url(
            "get_object", Params=params, ExpiresIn=int(expires.total_seconds())
        )

    async def list_objects(self, prefix: str, limit: int) -> list[StoredObject]:
        found: list[StoredObject] = []
        token: str | None = None
        while len(found) < limit:
            params: dict[str, Any] = {
                "Bucket": self.bucket,
                "Prefix": prefix,
                "MaxKeys": min(1000, limit - len(found)),
            }
            if token:
                params["ContinuationToken"] = token
            page = await self._call(self.client.list_objects_v2, **params)
            found += [
                StoredObject(o["Key"], o["Size"], o["LastModified"])
                for o in page.get("Contents", [])
            ]
            token = page.get("NextContinuationToken")
            if not page.get("IsTruncated") or not token:
                break
        return found[:limit]


def private_base_url(settings: Settings) -> str:
    """Where the API serves the private local store: next to /media."""
    return settings.media_base_url.rstrip("/").rsplit("/", 1)[0] + "/media-private"


def create_storage(settings: Settings, metrics: GatewayMetrics | None = None) -> Storage:
    """The public store."""
    if settings.s3_bucket:
        return S3Storage.from_settings(settings, metrics=metrics)
    return LocalStorage(settings.media_root, settings.media_base_url)


def create_private_storage(settings: Settings, metrics: GatewayMetrics | None = None) -> Storage:
    """The private store: raw uploads in quarantine, and private files."""
    if settings.s3_bucket:
        return S3Storage.from_settings(settings, settings.s3_private_bucket, metrics)
    secret = hashlib.sha256(b"media-private:" + settings.jwt_secret.get_secret_value().encode())
    return LocalStorage(
        settings.media_local_private_root, private_base_url(settings), secret.digest()
    )


async def serve_private(request: Request) -> Response:
    """GET /media-private/{key}: a local private file, for a genuine unexpired link only.
    Development and tests; hosted, the bucket serves its own presigned links."""
    store = request.app.state.private_storage
    key: str = request.path_params["key"]
    params = dict(request.query_params)
    if not isinstance(store, LocalStorage) or not store.check(key, params):
        return Response(status_code=404)
    try:
        path = store._path(key)
    except ValueError:
        return Response(status_code=404)
    if not path.is_file():
        return Response(status_code=404)
    headers = {"Cache-Control": "private, no-store"}
    if "name" in params:
        headers["Content-Disposition"] = attachment(params["name"])
    return FileResponse(path, headers=headers)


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
