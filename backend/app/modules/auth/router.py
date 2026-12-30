import secrets
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app import rate_policies
from app.core.config import Settings
from app.core.deps import (
    CurrentPrincipal,
    CurrentUser,
    EmailSenderDep,
    SessionDep,
    SettingsDep,
)
from app.core.email import send_quietly
from app.core.error_catalog import documents
from app.core.errors import NotFoundError, UnauthenticatedError
from app.gateway import (
    RateLimitedError,
    RateLimiterDep,
    client_ip,
    human_check,
    human_check_after_failures,
    note_failure,
    rate_limit,
)
from app.gateway.identity import GoogleVerifier
from app.modules.auth.google import GoogleSignIn
from app.modules.auth.repository import AuthRepository
from app.modules.auth.schemas import (
    AcceptedResponse,
    EndedResponse,
    ForgotPasswordRequest,
    GoogleCredential,
    GoogleIdentityOut,
    GoogleLink,
    IdentitiesOut,
    LoginRequest,
    NonceResponse,
    RegisterRequest,
    ResetPasswordRequest,
    SessionList,
    SessionOut,
    TokenResponse,
)
from app.modules.auth.service import AuthService, ResetEmailsCapped, TokenPair
from app.modules.auth.sessions import SessionService
from app.modules.users.models import User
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
    responses=documents(
        "EMAIL_ALREADY_REGISTERED", "HUMAN_CHECK_FAILED", "RATE_LIMITED", "SERVER_BUSY"
    ),
    status_code=status.HTTP_201_CREATED,
    response_model=UserOut,
    dependencies=[rate_limit(rate_policies.REGISTER), human_check()],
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
        "INVALID_CREDENTIALS",
        (403, "ACCOUNT_SUSPENDED"),
        "HUMAN_CHECK_FAILED",
        "RATE_LIMITED",
        "SERVER_BUSY",
    ),
    response_model=TokenResponse,
    dependencies=[rate_limit(rate_policies.LOGIN_PER_IP), human_check_after_failures()],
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
    # Here and not in `rate_limit()`, which reads the body as it was sent: one email can be written
    # in many ways, and each would have its own count.
    await limiter.hit_all(
        (rate_policies.LOGIN, (client_ip(request), email)),
        (rate_policies.LOGIN_PER_EMAIL, (email,)),
        request=request,
    )
    try:
        pair = await AuthService(session, settings).login(body.email, body.password, request)
    except UnauthenticatedError:
        await note_failure(request)  # after a few, this address needs the bot check
        raise
    return _token_response(pair, response, settings)


RefreshCookie = Annotated[str | None, Cookie(alias=REFRESH_COOKIE, include_in_schema=False)]


@router.post(
    "/refresh",
    responses=documents(
        "UNAUTHENTICATED",
        "REFRESH_TOKEN_REUSED",
        "SESSION_ENDED",
        (403, "ACCOUNT_SUSPENDED"),
        "RATE_LIMITED",
    ),
    response_model=TokenResponse,
    dependencies=[rate_limit(rate_policies.REFRESH)],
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
    responses=documents("HUMAN_CHECK_FAILED", "RATE_LIMITED"),
    status_code=status.HTTP_202_ACCEPTED,
    response_model=AcceptedResponse,
    dependencies=[
        rate_limit(rate_policies.FORGOT_PASSWORD, rate_policies.FORGOT_PASSWORD_PER_DAY),
        human_check(),
    ],
)
async def forgot_password(
    body: ForgotPasswordRequest,
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    sender: EmailSenderDep,
    tasks: BackgroundTasks,
    limiter: RateLimiterDep,
) -> AcceptedResponse:
    try:
        await limiter.hit(rate_policies.FORGOT_PASSWORD_PER_EMAIL, body.email.lower())
    except RateLimitedError:
        return AcceptedResponse()  # nobody's inbox can be flooded, and nobody learns why
    try:
        email = await AuthService(session, settings).forgot_password(body.email)
    except ResetEmailsCapped:
        tasks.add_task(request.app.state.error_alerts.reset_emails_capped)
        return AcceptedResponse()
    if email is not None:
        # After the response, or its timing would show which accounts exist.
        tasks.add_task(send_quietly, sender, email)
    return AcceptedResponse()


@router.post(
    "/reset-password",
    responses=documents("INVALID_RESET_TOKEN", "RATE_LIMITED", "SERVER_BUSY"),
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[rate_limit(rate_policies.RESET_PASSWORD)],
)
async def reset_password(
    body: ResetPasswordRequest,
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    sender: EmailSenderDep,
    tasks: BackgroundTasks,
) -> Response:
    """Set a new password with the emailed code. Signs out every device, and disconnects a
    Google account whose email is not the account's own (any Google account, for admins)."""
    email = await AuthService(session, settings).reset_password(
        body.token, body.new_password, request
    )
    if email is not None:
        tasks.add_task(send_quietly, sender, email)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- sessions (GW§7.3) ---------------------------------------------------------------------


@router.get("/sessions", response_model=SessionList)
async def list_sessions(
    user: CurrentUser, principal: CurrentPrincipal, session: SessionDep
) -> SessionList:
    """Where this account is signed in, most recently used first. `current` is this one."""
    found = await SessionService(session).list(user)
    return SessionList(
        items=[
            SessionOut.model_validate(s).model_copy(
                update={"current": s.id == principal.session_id}
            )
            for s in found
        ]
    )


@router.delete(
    "/sessions/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=documents("NOT_FOUND"),
)
async def end_session(
    session_id: uuid.UUID,
    user: CurrentUser,
    principal: CurrentPrincipal,
    session: SessionDep,
    settings: SettingsDep,
) -> Response:
    """Sign out one device. Its access token stops working at its next request. Ending the
    current session also clears this browser's refresh cookie."""
    await SessionService(session).end(user, session_id)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    if session_id == principal.session_id:
        clear_refresh_cookie(response, settings)
    return response


@router.post("/sessions/end-others", response_model=EndedResponse)
async def end_other_sessions(
    user: CurrentUser, principal: CurrentPrincipal, session: SessionDep
) -> EndedResponse:
    """Sign out everywhere but here."""
    ended = await SessionService(session).end_others(user, principal.session_id)
    return EndedResponse(ended=ended)


# --- Google (GW§7.4) -----------------------------------------------------------------------

GOOGLE_NONCE_COOKIE = "google_nonce"
GOOGLE_NONCE_SECONDS = 600


def get_google(request: Request) -> GoogleVerifier:
    """404 while Google sign-in is off (GOOGLE_CLIENT_ID unset)."""
    verifier: GoogleVerifier | None = request.app.state.google
    if verifier is None:
        raise NotFoundError()
    return verifier


GoogleDep = Annotated[GoogleVerifier, Depends(get_google)]
NonceCookie = Annotated[str | None, Cookie(alias=GOOGLE_NONCE_COOKIE, include_in_schema=False)]


def _clear_nonce(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        GOOGLE_NONCE_COOKIE,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite=settings.refresh_cookie_samesite,
    )


@router.get(
    "/google/nonce",
    responses=documents("NOT_FOUND", "RATE_LIMITED"),
    response_model=NonceResponse,
    dependencies=[rate_limit(rate_policies.LOGIN_PER_IP)],
)
async def google_nonce(_: GoogleDep, response: Response, settings: SettingsDep) -> NonceResponse:
    """A one-time value for the Google button. Google puts it into the ID token; the API
    compares it with the copy in an `HttpOnly` cookie, so a token can't be replayed elsewhere."""
    nonce = secrets.token_urlsafe(24)
    response.set_cookie(
        GOOGLE_NONCE_COOKIE,
        nonce,
        max_age=GOOGLE_NONCE_SECONDS,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite=settings.refresh_cookie_samesite,
    )
    return NonceResponse(nonce=nonce)


@router.post(
    "/google",
    responses=documents(
        "NOT_FOUND",
        "GOOGLE_TOKEN_INVALID",
        "ACCOUNT_EXISTS_LINK_REQUIRED",
        (403, "ACCOUNT_SUSPENDED"),
        "ADMIN_PASSWORD_ONLY",
        "RATE_LIMITED",
    ),
    response_model=TokenResponse,
    dependencies=[rate_limit(rate_policies.LOGIN_PER_IP)],
)
async def google_sign_in(
    body: GoogleCredential,
    verifier: GoogleDep,
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    google_nonce: NonceCookie = None,
) -> TokenResponse:
    """Sign in with Google's ID token. A Google account seen for the first time becomes a new
    traveler, unless its email already has an account: then `409 ACCOUNT_EXISTS_LINK_REQUIRED`
    (sign in with the password and connect Google from the account)."""
    _clear_nonce(response, settings)
    pair = await GoogleSignIn(session, settings, verifier).sign_in(
        body.credential, google_nonce, request
    )
    return _token_response(pair, response, settings)


async def _identities(user: User, session: AsyncSession, request: Request) -> IdentitiesOut:
    google = next(
        (i for i in await AuthRepository(session).identities_of(user.id) if i.provider == "google"),
        None,
    )
    return IdentitiesOut(
        has_password=user.password_hash is not None,
        google=GoogleIdentityOut(
            email=google.email_at_link,
            linked_at=google.created_at,
            last_used_at=google.last_used_at,
        )
        if google
        else None,
        google_available=request.app.state.google is not None,
    )


@router.get("/identities", response_model=IdentitiesOut)
async def list_identities(
    user: CurrentUser, session: SessionDep, request: Request
) -> IdentitiesOut:
    """The ways into this account: a password, Google."""
    return await _identities(user, session, request)


@router.post(
    "/identities/google",
    responses=documents(
        "NOT_FOUND",
        "GOOGLE_TOKEN_INVALID",
        "IDENTITY_ALREADY_LINKED",
        "PASSWORD_SIGN_IN_REQUIRED",
        "WRONG_PASSWORD",
        "ADMIN_PASSWORD_ONLY",
        "SESSION_ENDED",
        "RATE_LIMITED",
        "SERVER_BUSY",
    ),
    response_model=IdentitiesOut,
    dependencies=[
        rate_limit(rate_policies.LOGIN_PER_IP, rate_policies.GOOGLE_LINK),
    ],
)
async def link_google(
    user: CurrentUser,
    principal: CurrentPrincipal,
    body: GoogleLink,
    verifier: GoogleDep,
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    sender: EmailSenderDep,
    tasks: BackgroundTasks,
    google_nonce: NonceCookie = None,
) -> IdentitiesOut:
    """Connect a Google account, from a session that began with the password and with the
    password sent again. The owner gets an email. Not for admins."""
    _clear_nonce(response, settings)
    email = await GoogleSignIn(session, settings, verifier).link(
        user, principal, body.credential, google_nonce, body.password
    )
    if email is not None:
        tasks.add_task(send_quietly, sender, email)
    return await _identities(user, session, request)


@router.delete(
    "/identities/google",
    responses=documents("NOT_FOUND", "LAST_SIGN_IN_METHOD"),
    response_model=IdentitiesOut,
)
async def unlink_google(
    user: CurrentUser,
    principal: CurrentPrincipal,
    session: SessionDep,
    request: Request,
    settings: SettingsDep,
) -> IdentitiesOut:
    """Disconnect Google, and sign out the devices that used it, except this one. Refused while
    it is the only way in (no password yet)."""
    verifier = request.app.state.google
    await GoogleSignIn(session, settings, verifier).unlink(user, principal)
    return await _identities(user, session, request)
