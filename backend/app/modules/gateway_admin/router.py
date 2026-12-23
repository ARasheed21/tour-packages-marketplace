import hashlib
import uuid

from fastapi import APIRouter, Request, Response, status

from app.core.deps import AdminUser, SessionDep, SettingsDep
from app.core.error_catalog import documents
from app.core.errors import NotFoundError
from app.gateway import GatewayError, RateLimitedError, gateway_of
from app.gateway.identity import authenticator_of, credentials_of
from app.modules.gateway_admin.api_keys import create_key, list_keys, revoke_key
from app.modules.gateway_admin.schemas import (
    ApiKeyCreate,
    ApiKeyCreated,
    ApiKeyList,
    ApiKeyOut,
    BlockCreate,
    BlockList,
    BlockOut,
    EdgeConfig,
)
from app.modules.gateway_admin.service import active_blocks, add_block, remove_block

admin_router = APIRouter(prefix="/admin/blocks", tags=["admin: gateway"])


def _refresh(request: Request) -> None:
    gateway = gateway_of(request)
    if gateway is not None:
        gateway.blocks.invalidate()


@admin_router.get("", response_model=BlockList)
async def list_blocks(_: AdminUser, session: SessionDep) -> BlockList:
    """Addresses and networks the API refuses now (at most 1000). Expired ones are left out."""
    blocks = await active_blocks(session)
    return BlockList(items=[BlockOut.model_validate(b) for b in blocks])


@admin_router.post(
    "",
    responses=documents("BLOCK_TOO_WIDE", "BLOCK_OWN_ADDRESS", "BLOCK_EXISTS", "TOO_MANY_BLOCKS"),
    status_code=status.HTTP_201_CREATED,
    response_model=BlockOut,
)
async def create_block(
    body: BlockCreate, admin: AdminUser, session: SessionDep, request: Request
) -> BlockOut:
    """Refuse every request from an address or network, within a minute, with `403 BLOCKED`."""
    caller = request.client.host if request.client else None
    block = await add_block(session, body, admin.id, caller)
    _refresh(request)
    return BlockOut.model_validate(block)


@admin_router.delete("/{block_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_block(
    block_id: uuid.UUID, admin: AdminUser, session: SessionDep, request: Request
) -> Response:
    await remove_block(session, block_id, admin.id)
    _refresh(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


keys_router = APIRouter(prefix="/admin/api-keys", tags=["admin: gateway"])


@keys_router.get("", response_model=ApiKeyList)
async def list_api_keys(_: AdminUser, session: SessionDep) -> ApiKeyList:
    """Keys for machines, newest first (at most 200), revoked ones included."""
    return ApiKeyList(items=[ApiKeyOut.model_validate(k) for k in await list_keys(session)])


@keys_router.post("", status_code=status.HTTP_201_CREATED, response_model=ApiKeyCreated)
async def create_api_key(
    body: ApiKeyCreate, admin: AdminUser, session: SessionDep, settings: SettingsDep
) -> ApiKeyCreated:
    """A new key. The answer holds the whole key once: copy it now, only a hash is kept. Send it
    as `Authorization: ApiKey <key>` or `X-API-Key: <key>`."""
    key, raw = await create_key(session, body, admin.id, live=settings.hosted)
    return ApiKeyCreated(**ApiKeyOut.model_validate(key).model_dump(), key=raw)


@keys_router.delete("/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_api_key(key_id: uuid.UUID, admin: AdminUser, session: SessionDep) -> Response:
    """Revoke a key: it stops working at once. The row stays, for the record."""
    await revoke_key(session, key_id, admin.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


edge_router = APIRouter(include_in_schema=False)
EDGE_SCOPE = "edge:config"


async def _is_edge(request: Request) -> bool:
    """The website's server (its secret), or an API key with the edge:config scope."""
    if request.scope.get("state", {}).get("edge"):
        return True
    found = credentials_of(request)
    if found is None or found.scheme != "api_key":
        return False
    try:
        facts = await authenticator_of(request).check_api_key(request, found.value)
    except RateLimitedError:
        raise
    except GatewayError:
        return False
    return EDGE_SCOPE in facts.scopes


@edge_router.get("/internal/edge-config", response_model=EdgeConfig)
async def edge_config(request: Request, response: Response) -> EdgeConfig | Response:
    """What the website's server needs to turn requests away itself: the blocked networks. To
    anyone else it answers 404, like a route that does not exist."""
    gateway = gateway_of(request)
    if gateway is None or not await _is_edge(request):
        raise NotFoundError()
    blocks = sorted(str(network) for network in await gateway.blocks.networks())
    version = hashlib.sha256("\n".join(blocks).encode()).hexdigest()[:16]
    headers = {"ETag": f'"{version}"', "Cache-Control": "no-store"}
    if request.headers.get("if-none-match") == headers["ETag"]:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    response.headers.update(headers)
    return EdgeConfig(version=version, blocks=blocks)
