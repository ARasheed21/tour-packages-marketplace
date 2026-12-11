from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.models import User
from app.modules.users.schemas import UpdateMeRequest


class UserService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def update_me(self, user: User, data: UpdateMeRequest) -> User:
        changes = data.model_dump(exclude_unset=True)
        for field, value in changes.items():
            setattr(user, field, value)
        await self.session.commit()
        await self.session.refresh(user)
        return user
