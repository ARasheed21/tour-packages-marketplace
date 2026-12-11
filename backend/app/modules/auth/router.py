from datetime import datetime

from fastapi import APIRouter, Response, status

from app.core.config import Settings
from app.core.deps import SessionDep, SettingsDep
from app.modules.auth.schemas import LoginRequest, RegisterRequest, TokenResponse
from app.modules.auth.service import AuthService, TokenPair
from app.modules.users.schemas import UserOut

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE = "refresh_token"
REFRESH_COOKIE_PATH = "/api/v1/auth"


def set_refresh_cookie(
    response: Response, raw: str, expires_at: datetime, settings: Settings
) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        raw,
        expires=expires_at,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite=settings.refresh_cookie_samesite,
    )


def clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        REFRESH_COOKIE,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite=settings.refresh_cookie_samesite,
    )


def _token_response(pair: TokenPair, response: Response, settings: Settings) -> TokenResponse:
    set_refresh_cookie(response, pair.refresh_raw, pair.refresh_expires_at, settings)
    return TokenResponse(
        access_token=pair.access_token,
        expires_in=pair.expires_in,
        user=UserOut.from_user(pair.user),
    )


@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=UserOut)
async def register(body: RegisterRequest, session: SessionDep, settings: SettingsDep) -> UserOut:
    user = await AuthService(session, settings).register(body)
    return UserOut.from_user(user)


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest, response: Response, session: SessionDep, settings: SettingsDep
) -> TokenResponse:
    pair = await AuthService(session, settings).login(body.email, body.password)
    return _token_response(pair, response, settings)
