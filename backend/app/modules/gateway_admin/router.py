import uuid

from fastapi import APIRouter, Request, Response, status

from app.core.deps import AdminUser, SessionDep
from app.core.error_catalog import documents
from app.gateway import gateway_of
from app.modules.gateway_admin.schemas import BlockCreate, BlockList, BlockOut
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
