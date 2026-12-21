"""The block list (GW§6.4): admins add and remove entries; the gateway reads the active ones."""

import ipaddress
import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.core.clock import utc_now
from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.modules.audit.service import record
from app.modules.gateway_admin.models import GatewayBlock
from app.modules.gateway_admin.schemas import BlockCreate

MAX_BLOCKS = 1000


def _active(now: datetime) -> object:
    return or_(GatewayBlock.expires_at.is_(None), GatewayBlock.expires_at > now)


async def active_blocks(session: AsyncSession, now: datetime | None = None) -> list[GatewayBlock]:
    stmt = (
        select(GatewayBlock)
        .where(_active(now or utc_now()))  # type: ignore[arg-type]
        .order_by(GatewayBlock.created_at.desc(), GatewayBlock.id)
    )
    return list((await session.scalars(stmt)).all())


async def active_networks(session: AsyncSession, now: datetime | None = None) -> Sequence[str]:
    stmt = select(GatewayBlock.network).where(_active(now or utc_now()))  # type: ignore[arg-type]
    return [str(n) for n in (await session.scalars(stmt)).all()]


async def add_block(
    session: AsyncSession, data: BlockCreate, admin_id: uuid.UUID, caller: str | None
) -> GatewayBlock:
    network = ipaddress.ip_network(data.network, strict=False)
    if network.prefixlen == 0:
        raise UnprocessableError("BLOCK_TOO_WIDE", "That would block everyone.")
    if caller and _contains(network, caller):
        raise UnprocessableError("BLOCK_OWN_ADDRESS", "That would block your own address.")
    if data.expires_at is not None and data.expires_at <= utc_now():
        raise UnprocessableError("VALIDATION_ERROR", "expires_at must be in the future.")
    await _make_room(session)
    return await _insert(session, str(network), data.reason, admin_id, data.expires_at)


async def add_automatic_block(
    session: AsyncSession, network: str, reason: str, until: datetime
) -> None:
    """By the system, after many refused sign-ins from one address. An existing entry stays."""
    found = await session.scalar(select(GatewayBlock).where(GatewayBlock.network == network))
    if found is not None:
        return
    await _insert(session, network, reason, None, until)


async def remove_block(session: AsyncSession, block_id: uuid.UUID, admin_id: uuid.UUID) -> None:
    block = await session.get(GatewayBlock, block_id, with_for_update=True)
    if block is None:
        raise NotFoundError()
    await session.delete(block)
    await record(
        session,
        AuditEntry(
            actor_id=admin_id,
            action="gateway.block_removed",
            entity_type="gateway_block",
            entity_id=block.id,
            metadata={"network": str(block.network)},
        ),
    )
    await session.commit()


async def delete_expired(session: AsyncSession, now: datetime | None = None) -> int:
    result = await session.execute(
        delete(GatewayBlock).where(GatewayBlock.expires_at <= (now or utc_now()))
    )
    return int(getattr(result, "rowcount", 0) or 0)


def _contains(network: ipaddress.IPv4Network | ipaddress.IPv6Network, host: str) -> bool:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address in network


async def _make_room(session: AsyncSession) -> None:
    await delete_expired(session)
    count = await session.scalar(select(func.count()).select_from(GatewayBlock))
    if (count or 0) >= MAX_BLOCKS:
        raise ConflictError("TOO_MANY_BLOCKS", f"The list holds at most {MAX_BLOCKS} entries.")


async def _insert(
    session: AsyncSession,
    network: str,
    reason: str,
    actor: uuid.UUID | None,
    expires_at: datetime | None,
) -> GatewayBlock:
    if await session.scalar(select(GatewayBlock.id).where(GatewayBlock.network == network)):
        raise ConflictError("BLOCK_EXISTS", "This network is already blocked.")
    block = GatewayBlock(network=network, reason=reason, created_by=actor, expires_at=expires_at)
    session.add(block)
    await session.flush()
    await record(
        session,
        AuditEntry(
            actor_id=actor,
            action="gateway.block_added",
            entity_type="gateway_block",
            entity_id=block.id,
            metadata={"network": network, "automatic": actor is None},
        ),
    )
    await session.commit()
    return block
