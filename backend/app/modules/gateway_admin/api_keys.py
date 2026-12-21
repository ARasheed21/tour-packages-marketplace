"""API keys for machines (GW§7.5): admins create, list and revoke them. Audited."""

import uuid
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry, JsonScalar
from app.core.clock import utc_now
from app.core.errors import NotFoundError
from app.gateway.identity import generate_key
from app.modules.audit.service import record
from app.modules.gateway_admin.models import ApiKey
from app.modules.gateway_admin.schemas import ApiKeyCreate

LIST_LIMIT = 200


async def create_key(
    session: AsyncSession, body: ApiKeyCreate, admin_id: uuid.UUID, *, live: bool
) -> tuple[ApiKey, str]:
    """The key's row and the whole key, which is never stored."""
    new = generate_key("live" if live else "test")
    now = utc_now()
    key = ApiKey(
        name=body.name,
        prefix=new.prefix,
        key_hash=new.key_hash,
        scopes=sorted(set(body.scopes)),
        rate_per_minute=body.rate_per_minute,
        created_by=admin_id,
        created_at=now,
        expires_at=now + timedelta(days=body.expires_in_days) if body.expires_in_days else None,
    )
    session.add(key)
    await session.flush()
    await _audit(session, admin_id, key.id, "api_key.created", scopes=",".join(key.scopes))
    await session.commit()
    return key, new.raw


async def list_keys(session: AsyncSession) -> list[ApiKey]:
    stmt = select(ApiKey).order_by(ApiKey.created_at.desc()).limit(LIST_LIMIT)
    return list((await session.scalars(stmt)).all())


async def revoke_key(session: AsyncSession, key_id: uuid.UUID, admin_id: uuid.UUID) -> None:
    key = await session.get(ApiKey, key_id, with_for_update=True)
    if key is None or key.revoked_at is not None:
        raise NotFoundError()
    key.revoked_at = utc_now()
    await _audit(session, admin_id, key.id, "api_key.revoked")
    await session.commit()


async def _audit(
    session: AsyncSession, admin_id: uuid.UUID, key_id: uuid.UUID, action: str, **facts: JsonScalar
) -> None:
    await record(
        session,
        AuditEntry(
            actor_id=admin_id,
            action=action,
            entity_type="api_key",
            entity_id=key_id,
            metadata=facts or None,
        ),
    )
