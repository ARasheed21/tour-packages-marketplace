from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.request_id import request_id_ctx
from app.modules.audit.models import AuditEvent
from app.modules.audit.service import record_audit
from tests.factories import make_user


async def test_record_audit_stores_event(db_session: AsyncSession) -> None:
    admin = await make_user(db_session)
    entity = uuid7()
    token = request_id_ctx.set("req_test123")
    try:
        await record_audit(
            db_session,
            actor_id=admin.id,
            action="provider.approved",
            entity_type="provider",
            entity_id=entity,
            metadata={"from": "pending", "to": "approved"},
        )
    finally:
        request_id_ctx.reset(token)
    row = (await db_session.execute(select(AuditEvent))).scalar_one()
    assert row.actor_id == admin.id
    assert row.action == "provider.approved"
    assert row.entity_id == entity
    assert row.metadata_ == {"from": "pending", "to": "approved"}
    assert row.request_id == "req_test123"
