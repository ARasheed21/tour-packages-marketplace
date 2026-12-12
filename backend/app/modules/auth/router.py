from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, Request, Response, status

from app.core import rate_limit
from app.core.config import Settings
from app.core.deps import EmailSenderDep, SessionDep, SettingsDep
from app.core.email import send_quietly
from app.core.error_catalog import documents
from app.core.rate_limit import RateLimitedError, RateLimiterDep, client_ip, limit_per_ip
from app.modules.auth.schemas import (
    AcceptedResponse,
    ForgotPasswordRequest,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    TokenResponse,
)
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


@router.post(
    "/register",
    responses=documents("EMAIL_ALREADY_REGISTERED", "RATE_LIMITED", "SERVER_BUSY"),
    status_code=status.HTTP_201_CREATED,
    response_model=UserOut,
    dependencies=[Depends(limit_per_ip(rate_limit.REGISTER, "register"))],
)
async def register(
    body: RegisterRequest,
    session: SessionDep,
    settings: SettingsDep,
) -> UserOut:
    user = await AuthService(session, settings).register(body)
    return UserOut.from_user(user)


@router.post(
    "/login",
    responses=documents(
        "INVALID_CREDENTIALS", (403, "ACCOUNT_SUSPENDED"), "RATE_LIMITED", "SERVER_BUSY"
    ),
    response_model=TokenResponse,
    dependencies=[Depends(limit_per_ip(rate_limit.LOGIN_PER_IP, "login-ip"))],
)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
) -> TokenResponse:
    email = body.email.lower()
    limiter.hit(rate_limit.LOGIN, "login", client_ip(request), email)
    limiter.hit(rate_limit.LOGIN_PER_EMAIL, "login-email", email)
    pair = await AuthService(session, settings).login(body.email, body.password, request)
    return _token_response(pair, response, settings)


RefreshCookie = Annotated[str | None, Cookie(alias=REFRESH_COOKIE, include_in_schema=False)]


@router.post(
    "/refresh",
    responses=documents(
        "UNAUTHENTICATED", "REFRESH_TOKEN_REUSED", (403, "ACCOUNT_SUSPENDED"), "RATE_LIMITED"
    ),
    response_model=TokenResponse,
    dependencies=[Depends(limit_per_ip(rate_limit.REFRESH, "refresh"))],
)
async def refresh(
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    refresh_token: RefreshCookie = None,
) -> TokenResponse:
    pair = await AuthService(session, settings).refresh(refresh_token)
    return _token_response(pair, response, settings)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    session: SessionDep, settings: SettingsDep, refresh_token: RefreshCookie = None
) -> Response:
    await AuthService(session, settings).logout(refresh_token)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_refresh_cookie(response, settings)
    return response


@router.post(
    "/forgot-password",
    responses=documents("RATE_LIMITED"),
    status_code=status.HTTP_202_ACCEPTED,
    response_model=AcceptedResponse,
    dependencies=[Depends(limit_per_ip(rate_limit.FORGOT_PASSWORD, "forgot"))],
)
async def forgot_password(
    body: ForgotPasswordRequest,
    session: SessionDep,
    settings: SettingsDep,
    sender: EmailSenderDep,
    tasks: BackgroundTasks,
    limiter: RateLimiterDep,
) -> AcceptedResponse:
    try:
        limiter.hit(rate_limit.FORGOT_PASSWORD_PER_EMAIL, "forgot-email", body.email.lower())
    except RateLimitedError:
        return AcceptedResponse()  # nobody's inbox can be flooded, and nobody learns why
    email = await AuthService(session, settings).forgot_password(body.email)
    if email is not None:
        # After the response, or its timing would show which accounts exist.
        tasks.add_task(send_quietly, sender, email)
    return AcceptedResponse()


@router.post(
    "/reset-password",
    responses=documents("INVALID_RESET_TOKEN", "RATE_LIMITED", "SERVER_BUSY"),
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(limit_per_ip(rate_limit.RESET_PASSWORD, "reset"))],
)
async def reset_password(
    body: ResetPasswordRequest, request: Request, session: SessionDep, settings: SettingsDep
) -> Response:
    await AuthService(session, settings).reset_password(body.token, body.new_password, request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
