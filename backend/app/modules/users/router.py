from fastapi import APIRouter

from app.core.deps import CurrentUser, SessionDep
from app.modules.users.schemas import UpdateMeRequest, UserOut
from app.modules.users.service import UserService

router = APIRouter(prefix="/me", tags=["me"])


@router.get("", response_model=UserOut)
async def get_me(user: CurrentUser) -> UserOut:
    return UserOut.from_user(user)


@router.patch("", response_model=UserOut)
async def update_me(body: UpdateMeRequest, user: CurrentUser, session: SessionDep) -> UserOut:
    updated = await UserService(session).update_me(user, body)
    return UserOut.from_user(updated)
