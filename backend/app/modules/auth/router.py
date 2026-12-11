from fastapi import APIRouter, status

from app.core.deps import SessionDep, SettingsDep
from app.modules.auth.schemas import RegisterRequest
from app.modules.auth.service import AuthService
from app.modules.users.schemas import UserOut

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=UserOut)
async def register(body: RegisterRequest, session: SessionDep, settings: SettingsDep) -> UserOut:
    user = await AuthService(session, settings).register(body)
    return UserOut.from_user(user)
