from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry, diff
from app.modules.audit.service import record
from app.modules.users.models import User
from app.modules.users.schemas import UpdateMeRequest


class UserService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def update_me(self, user: User, data: UpdateMeRequest) -> User:
        sent = data.model_dump(exclude_unset=True)
        before = {field: getattr(user, field) for field in sent}
        if changes := diff(before, sent, redact={"email", "phone"}):
            for field, value in sent.items():
                setattr(user, field, value)
            await record(
                self.session,
                AuditEntry(
                    actor_id=user.id,
                    action="user.profile_updated",
                    entity_type="user",
                    entity_id=user.id,
                    changes=changes,
                ),
            )
        await self.session.commit()
        await self.session.refresh(user)
        return user
