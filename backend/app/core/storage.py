"""Where uploaded files live. Services depend on the protocol, never on a concrete store."""

import asyncio
import mimetypes
import os
import secrets
from collections.abc import Iterable
from pathlib import Path
from typing import Annotated, Protocol

import structlog
from fastapi import Depends, Request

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
