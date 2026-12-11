"""Where uploaded files live. Services depend on the protocol, never on a concrete store."""

from typing import Annotated, Protocol

from fastapi import Depends, Request


class Storage(Protocol):
    def url(self, key: str) -> str: ...


class LocalStorage:
    """Files on local disk, served by the API itself. For development and tests."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def url(self, key: str) -> str:
        return f"{self.base_url}/{key}"


def get_storage(request: Request) -> Storage:
    storage: Storage = request.app.state.storage
    return storage


StorageDep = Annotated[Storage, Depends(get_storage)]
