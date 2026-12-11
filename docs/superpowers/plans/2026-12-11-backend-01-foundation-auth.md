# Backend Plan 1 — Foundation, Database and Auth Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A running, tested FastAPI backend skeleton with the error envelope, request IDs, structured logs, Postgres + Alembic, CI, and complete authentication (register traveler/provider, login, refresh rotation, logout, `/me`, password reset, suspension check, rate limits).

**Architecture:** Layered modular monolith under `backend/app/`. Shared infrastructure lives in `app/core/`; features live in `app/modules/<name>/` with `router.py` → `service.py` → `repository.py`, plus `models.py`, `schemas.py` and `policies.py`. Tests run against real Postgres, each test inside a rolled-back transaction.

**Tech Stack:** Python 3.12, uv, FastAPI, Pydantic v2 + pydantic-settings, SQLAlchemy 2 async + asyncpg, Alembic, pwdlib[argon2], PyJWT, slowapi, structlog, uuid6, pytest + pytest-asyncio + httpx, ruff, mypy, Docker, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-11-backend-mvp-design.md` (approved). Plans 2–6 cover the rest of §18 of the spec:
- Plan 2: catalog + providers
- Plan 3: tours + public browsing
- Plan 4: bookings
- Plan 5: reviews, admin, audit, settings, hardening
- Plan 6: deploy

## Global Constraints

- Python `>=3.12,<3.13`; all commands run from `backend/` via `uv run ...`.
- API prefix `/api/v1`; health endpoints `/health`, `/ready` are unprefixed.
- All timestamps are `timestamptz`, serialized as ISO 8601 UTC with a `Z` suffix.
- All primary keys are UUIDv7 (`uuid6.uuid7()`).
- Error body is always `{"error": {"code", "message", "details", "request_id"}}`.
- Access token TTL is 15 minutes, HS256, and the secret must be ≥ 32 bytes.
- The refresh token has a 30-day TTL and goes in an `HttpOnly` cookie named `refresh_token` with path `/api/v1/auth`.
- Passwords are hashed with Argon2id. Length must be 8–128 characters.
- Emails are stored lower-cased and are unique.
- Request DTOs use `model_config = ConfigDict(extra="forbid")`.
- Never log request bodies, passwords, tokens or unmasked emails.
- Routers contain no business rules and never return ORM objects.
- Commits use the message prefixes `feat:`, `test:`, `chore:` and `docs:`. Each one ends with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Email case:** registering `Ahmed@Example.com` after `ahmed@example.com` must return `409 EMAIL_ALREADY_REGISTERED`, and login must be case-insensitive. Tested in Task 6 and Task 7.
2. **Mass assignment:** a register body containing `role`, `status` or `approval_status` must be rejected with `422`, never honoured. Tested in Task 6.
3. **Suspended user with a still-valid access token** must get `403 ACCOUNT_SUSPENDED` on the next request. Tested in Task 5.
4. **Wrong token type:** an access token sent as a refresh cookie, or a refresh call with no cookie, must return `401 UNAUTHENTICATED`, not 500. Tested in Task 8.
5. **Malformed JSON or a wrong `Content-Type`** must return the `422 VALIDATION_ERROR` envelope with a request ID, not FastAPI's default shape. Tested in Task 2.

---

## File Structure

```text
backend/
├── pyproject.toml, uv.lock, .env.example, Dockerfile, entrypoint.sh, alembic.ini
├── app/
│   ├── main.py                       create_app()
│   ├── core/
│   │   ├── config.py                 Settings, get_settings()
│   │   ├── errors.py                 AppError hierarchy + handlers
│   │   ├── request_id.py             RequestIdMiddleware, request_id_ctx
│   │   ├── logging.py                configure_logging(), mask_email()
│   │   ├── db.py                     Base, mixins, engine/session, get_session()
│   │   ├── security.py               password hashing, JWT, opaque tokens
│   │   ├── deps.py                   get_current_user, require_roles
│   │   ├── rate_limit.py             limiter + key functions
│   │   ├── middleware.py             SecurityHeadersMiddleware, BodySizeLimitMiddleware
│   │   └── email.py                  EmailSender protocol, LoggingEmailSender
│   ├── modules/
│   │   ├── health/router.py
│   │   ├── users/{models,schemas,repository,service,router}.py
│   │   └── auth/{models,schemas,repository,service,router}.py
├── migrations/ (env.py, versions/)
├── scripts/export_openapi.py, scripts/create_admin.py
└── tests/ (conftest.py, factories.py, unit/, integration/, security/)
docker-compose.yml, .github/workflows/ci.yml   (repo root)
```

---

### Task 1: Bootstrap the backend project, health endpoint and CI

**Files:**
- Create: `backend/pyproject.toml`, `backend/app/__init__.py`, `backend/app/main.py`, `backend/app/core/config.py`, `backend/app/modules/health/router.py`, `backend/.env.example`, `backend/tests/conftest.py`, `backend/tests/integration/test_health.py`, `docker-compose.yml`, `.github/workflows/ci.yml`

**Interfaces:**
- Produces:
  - `Settings` (pydantic-settings, env prefix none, reads `.env`) with these fields:
    - `environment: Literal["local","test","staging","production"]="local"`
    - `database_url: str`
    - `jwt_secret: SecretStr` (validator: ≥ 32 bytes)
    - `access_token_ttl_minutes: int = 15`
    - `refresh_token_ttl_days: int = 30`
    - `cors_origins: list[str] = ["http://localhost:5173"]`
    - `refresh_cookie_secure: bool = True`
    - `refresh_cookie_samesite: Literal["lax","strict","none"] = "lax"`
    - `log_level: str = "INFO"`
  - `get_settings() -> Settings` (cached)
  - `create_app(settings: Settings | None = None) -> FastAPI`
  - test fixture `client: httpx.AsyncClient`

- [ ] **Step 1:** Install uv (`pip install uv`). In `backend/`, run `uv init --app` and add the runtime deps:
  - `fastapi uvicorn[standard] pydantic-settings sqlalchemy[asyncio] asyncpg alembic pwdlib[argon2] pyjwt slowapi structlog uuid6 email-validator python-multipart`
  - dev deps: `pytest pytest-asyncio httpx ruff mypy asgi-lifespan`

  Configure:
  - pytest `asyncio_mode = "auto"`
  - ruff line length 100, rules `E,F,I,UP,B,SIM,ASYNC`
  - mypy `strict = true` on `app`
- [ ] **Step 2: Write the failing test** `tests/integration/test_health.py`:

```python
async def test_health_returns_ok(client):
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
```

- [ ] **Step 3:** Run `uv run pytest tests/integration/test_health.py -v`. Expected: FAIL (import error, no `app.main`).
- [ ] **Step 4:** Implement `Settings`, `get_settings`, `create_app` (stores settings on `app.state.settings`, includes the health router) and `GET /health`. In `tests/conftest.py`:
  - set env defaults for tests (`environment=test`, a 32+ byte secret, `DATABASE_URL` from `TEST_DATABASE_URL` or `postgresql+asyncpg://tpm:tpm@localhost:5433/tpm_test`)
  - provide `client` via `httpx.AsyncClient(transport=ASGITransport(app))`
- [ ] **Step 5:** Run the test again. Expected: PASS.
- [ ] **Step 6:** Create `docker-compose.yml` with:
  - service `db`: `postgres:16`, port `5433:5432`, user/password/db `tpm`, and an init SQL that also creates `tpm_test`
  - service `api` (build `./backend`, profile `full`)

  Create `.env.example` listing every Settings field with safe placeholder values.
- [ ] **Step 7:** Create `.github/workflows/ci.yml`. It runs on push to `main` and on PRs, with a `postgres:16` service on 5432 and `TEST_DATABASE_URL=postgresql+asyncpg://tpm:tpm@localhost:5432/tpm_test`. Steps: checkout, `astral-sh/setup-uv`, `uv sync --frozen`, `ruff check`, `ruff format --check`, `mypy app`, `pytest -q`. The working directory is `backend`.
- [ ] **Step 8:** Run `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q`. Expected: all pass.
- [ ] **Step 9: Commit:** `chore: bootstrap FastAPI backend, docker-compose and CI`

### Task 2: Error envelope, request IDs and structured logging

**Files:**
- Create: `app/core/errors.py`, `app/core/request_id.py`, `app/core/logging.py`, `tests/integration/test_errors.py`, `tests/unit/test_logging.py`
- Modify: `app/main.py`

**Interfaces:**
- Produces:
  - `class AppError(Exception)` with `__init__(self, code: str, message: str, status_code: int, details: dict | list | None = None)`
  - Subclasses with fixed status and default code:
    - `NotFoundError(404, "NOT_FOUND")`
    - `ConflictError(409, code required)`
    - `ForbiddenError(403, "FORBIDDEN")`
    - `UnauthenticatedError(401, "UNAUTHENTICATED")`
    - `UnprocessableError(422, code required)`
  - `register_exception_handlers(app: FastAPI) -> None`
  - `request_id_ctx: ContextVar[str]`
  - `RequestIdMiddleware` (reads or creates `X-Request-ID` as `req_<uuid7 hex>`, echoes it in the response header, binds it to structlog contextvars, and logs one access line with `method`, `path` = route template, `status`, `duration_ms`)
  - `configure_logging(level: str) -> None`
  - `mask_email(email: str) -> str`

- [ ] **Step 1: Write failing tests:**

```python
async def test_unknown_route_uses_envelope(client):
    r = await client.get("/nope")
    body = r.json()
    assert r.status_code == 404
    assert body["error"]["code"] == "NOT_FOUND"
    assert body["error"]["request_id"] == r.headers["X-Request-ID"]

async def test_incoming_request_id_is_echoed(client):
    r = await client.get("/health", headers={"X-Request-ID": "req_abc"})
    assert r.headers["X-Request-ID"] == "req_abc"

async def test_malformed_json_is_validation_error(client, app_with_echo_route):
    r = await client.post("/_test/echo", content=b"{bad", headers={"Content-Type": "application/json"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"
    assert isinstance(r.json()["error"]["details"], list)

async def test_unhandled_exception_is_500_without_trace(client, app_with_boom_route):
    r = await client.get("/_test/boom")
    assert r.status_code == 500
    assert r.json()["error"] == {"code": "INTERNAL_ERROR", "message": "An unexpected error occurred.",
                                 "details": None, "request_id": r.headers["X-Request-ID"]}

def test_mask_email():
    assert mask_email("ahmed@example.com") == "a***@example.com"
```

  `app_with_echo_route` and `app_with_boom_route` are conftest fixtures that add test-only routes to the app.
- [ ] **Step 2:** Run `uv run pytest tests/integration/test_errors.py tests/unit/test_logging.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement the handlers for `AppError`, `RequestValidationError`, Starlette `HTTPException` (mapping 404 → `NOT_FOUND`, 405 → `METHOD_NOT_ALLOWED`, others → `HTTP_<status>`) and `Exception` (log with `exc_info`, return 500). For validation errors, `details` is a list of `{"field": ".".join(loc[1:]), "reason": msg}`. Implement the middleware and logging (structlog JSON renderer with ISO UTC timestamps).
- [ ] **Step 4:** Run the tests again. Expected: PASS.
- [ ] **Step 5: Commit:** `feat: add error envelope, request IDs and structured logging`

### Task 3: Database foundation, Alembic, test transactions and `/ready`

**Files:**
- Create: `app/core/db.py`, `alembic.ini`, `migrations/env.py`, `migrations/script.py.mako`, `migrations/versions/0001_extensions.py`, `tests/integration/test_ready.py`
- Modify: `tests/conftest.py`, `app/modules/health/router.py`

**Interfaces:**
- Produces:
  - `class Base(DeclarativeBase)`, with a naming convention for constraints
  - `UUIDPkMixin` (`id: Mapped[uuid.UUID]`, default `uuid7`)
  - `TimestampMixin` (`created_at`, `updated_at`, `timestamptz`, server default `now()`, `updated_at` onupdate)
  - `create_engine_from_settings(settings) -> AsyncEngine`
  - `async def get_session(request: Request) -> AsyncIterator[AsyncSession]` (session from `app.state.sessionmaker`; the service layer commits)
  - test fixtures `db_session: AsyncSession` and `client`, wired so app requests use that same session inside an outer transaction that's rolled back after each test (`join_transaction_mode="create_savepoint"`)

- [ ] **Step 1: Write failing tests:**

```python
async def test_ready_when_db_up(client):
    r = await client.get("/ready")
    assert r.status_code == 200 and r.json() == {"status": "ready"}

async def test_ready_when_db_down(client_with_bad_db):
    r = await client_with_bad_db.get("/ready")
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "DB_UNAVAILABLE"

async def test_pg_trgm_extension_installed(db_session):
    assert (await db_session.execute(text("select 1 from pg_extension where extname='pg_trgm'"))).scalar() == 1
```

- [ ] **Step 2:** Run `docker compose up -d db`, then `uv run pytest tests/integration/test_ready.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `db.py`. Set up Alembic async `env.py` with the URL from `get_settings()` and `target_metadata = Base.metadata` (import all module models through `app/models_registry.py`). Migration `0001` runs `CREATE EXTENSION IF NOT EXISTS pg_trgm`. The session-scoped conftest fixture runs `alembic upgrade head` against the test DB once. `/ready` runs `SELECT 1` with a 2s `asyncio.timeout`, and raises `AppError("DB_UNAVAILABLE", "Database is not reachable.", 503)` on failure.
- [ ] **Step 4:** Run the tests again. Expected: PASS.
- [ ] **Step 5: Commit:** `feat: add database foundation, migrations and readiness check`

### Task 4: User and provider-profile models, password hashing

**Files:**
- Create: `app/modules/users/models.py`, `app/modules/auth/models.py`, `app/core/security.py` (password part), `migrations/versions/0002_users_auth.py`, `tests/unit/test_passwords.py`, `tests/integration/test_user_constraints.py`, `tests/factories.py`

**Interfaces:**
- Produces:
  - `UserRole(StrEnum)`: `traveler`, `provider`, `admin`
  - `UserStatus(StrEnum)`: `active`, `suspended`
  - `ApprovalStatus(StrEnum)`: `pending`, `approved`, `rejected`, `suspended`
  - `User`:
    - `id`, `name` (str, 1–120), `email` (unique index on `lower(email)`), `password_hash`, `role`, `status` (default `active`), `phone` (nullable, ≤ 32), timestamps
  - `ProviderProfile`:
    - `id`, `user_id` (FK unique, on delete cascade), `business_name`, `description`, `phone`, `location`, `contact_email`, `logo_url`, `approval_status` (default `pending`), `rejection_reason`, timestamps
    - relationship `User.provider_profile`
  - `RefreshToken`: `id`, `user_id`, `token_hash` (unique), `family_id`, `expires_at`, `revoked_at`, `replaced_by_id`, `created_at`
  - `PasswordResetToken`: `id`, `user_id`, `token_hash` (unique), `expires_at`, `used_at`, `created_at`
  - `hash_password(raw: str) -> str`, `verify_password(raw: str, hashed: str) -> bool`
  - factories: `async def make_user(session, *, role=UserRole.traveler, status=UserStatus.active, email=None, password="Passw0rd!") -> User` and `async def make_provider(session, *, approval_status=ApprovalStatus.approved) -> User`

- [ ] **Step 1: Write failing tests:**

```python
def test_hash_is_argon2id_and_verifies():
    h = hash_password("Passw0rd!")
    assert h.startswith("$argon2id$")
    assert verify_password("Passw0rd!", h) and not verify_password("wrong", h)

async def test_email_unique_case_insensitive(db_session):
    await make_user(db_session, email="a@x.com")
    with pytest.raises(IntegrityError):
        await make_user(db_session, email="A@X.com")
```

- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement the models, migration `0002` (Postgres enums named `user_role`, `user_status`, `approval_status`), hashing via `PasswordHash((Argon2Hasher(),))`, and the factories.
- [ ] **Step 4:** Run the tests, then `uv run alembic check` (no pending model changes). Expected: PASS.
- [ ] **Step 5: Commit:** `feat: add user, provider profile and token models`

### Task 5: Access tokens and the current-user dependencies

**Files:**
- Modify: `app/core/security.py`
- Create: `app/core/deps.py`, `tests/unit/test_jwt.py`, `tests/security/test_current_user.py`

**Interfaces:**
- Produces:
  - `create_access_token(user_id: UUID, role: UserRole, *, settings: Settings, now: datetime | None = None) -> str` with claims `sub`, `role`, `type="access"`, `iat`, `exp`, `jti`
  - `decode_access_token(token: str, settings: Settings) -> AccessClaims`, where `AccessClaims` is a Pydantic model with `sub: UUID` and `role: UserRole`. Raises `UnauthenticatedError("TOKEN_EXPIRED")` when expired, otherwise `UnauthenticatedError()`.
  - `new_opaque_token() -> tuple[str, str]` returns `(raw_urlsafe_43chars, sha256_hex)`; `hash_opaque_token(raw: str) -> str`
  - `get_current_user` dependency: reads the Bearer token, decodes it, loads the user, and raises `ForbiddenError("ACCOUNT_SUSPENDED", ...)` if the user is suspended; `401` if the user is missing
  - `require_roles(*roles: UserRole) -> Callable` dependency that raises `ForbiddenError()` when the role doesn't match
  - test helper `auth_headers(user) -> dict[str, str]`

- [ ] **Step 1: Write failing tests:**
  - unit: round-trip encode/decode
  - unit: expired token (`now` 16 minutes ago) → `TOKEN_EXPIRED`
  - unit: a token with `type="refresh"` → `UNAUTHENTICATED`
  - unit: a token signed with another secret → `UNAUTHENTICATED`
  - unit: `alg=none` → `UNAUTHENTICATED`
  - security (via a test-only route `GET /_test/whoami` protected by `get_current_user`):

```python
async def test_suspended_user_with_valid_token_is_rejected(client, db_session):
    user = await make_user(db_session)
    headers = auth_headers(user)
    user.status = UserStatus.suspended; await db_session.flush()
    r = await client.get("/_test/whoami", headers=headers)
    assert r.status_code == 403 and r.json()["error"]["code"] == "ACCOUNT_SUSPENDED"

async def test_missing_bearer_is_401(client):
    r = await client.get("/_test/whoami")
    assert r.status_code == 401 and r.json()["error"]["code"] == "UNAUTHENTICATED"
```

- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement using `jwt.encode/decode` with `algorithms=["HS256"]`, `options={"require": ["exp","iat","sub","type"]}`, and `HTTPBearer(auto_error=False)`.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5: Commit:** `feat: add JWT access tokens and current-user dependencies`

### Task 6: Registration (traveler and provider application)

**Files:**
- Create: `app/modules/auth/schemas.py`, `app/modules/auth/repository.py`, `app/modules/auth/service.py`, `app/modules/auth/router.py`, `app/modules/users/schemas.py`, `tests/integration/test_register.py`

**Interfaces:**
- Produces:
  - `RegisterRequest` (discriminated union on `account_type`):
    - `TravelerRegister{account_type: Literal["traveler"], name, email: EmailStr, password, phone?}`
    - `ProviderRegister{account_type: Literal["provider"], name, email, password, phone?, business_name (1–160), description?, location?}`
    - both use `extra="forbid"`; password 8–128 characters; `name` stripped and 1–120 characters
  - `UserOut{id, name, email, role, status, phone, created_at, provider: ProviderSummaryOut | None}`, where `ProviderSummaryOut{id, business_name, approval_status}`
  - `AuthService.register(data: RegisterRequest) -> User` (lower-cases the email; raises `ConflictError("EMAIL_ALREADY_REGISTERED", ...)`)
  - Route `POST /api/v1/auth/register` → `201 UserOut`

- [ ] **Step 1: Write failing tests:**
  - traveler registers → 201, `role == "traveler"`, no `password_hash` key in the body
  - provider registers → 201, `role == "provider"`, `provider.approval_status == "pending"`
  - duplicate email with different case → 409 `EMAIL_ALREADY_REGISTERED`
  - body with `"role": "admin"` → 422 `VALIDATION_ERROR` (and no user row is created)
  - password of 7 characters → 422; password of 129 characters → 422
  - `name` of only spaces → 422
  - provider registration without `business_name` → 422 with `details[0]["field"]` containing `business_name`
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement the repository (`get_user_by_email`, `add_user`), the service (one transaction: insert user, plus the profile for providers; catch `IntegrityError` → conflict) and the thin router.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5: Commit:** `feat: add traveler registration and provider application`

### Task 7: Login and refresh-token issuance

**Files:**
- Modify: `app/modules/auth/{schemas,repository,service,router}.py`
- Create: `tests/integration/test_login.py`

**Interfaces:**
- Produces:
  - `LoginRequest{email, password}`
  - `TokenResponse{access_token: str, token_type: Literal["bearer"], expires_in: int, user: UserOut}`
  - `TokenPair` (internal dataclass: `access_token`, `refresh_raw`, `refresh_expires_at`, `user`)
  - `AuthService.login(email: str, password: str) -> TokenPair`, which:
    - raises `UnauthenticatedError("INVALID_CREDENTIALS", "Email or password is incorrect.")` for an unknown email or a wrong password
    - verifies a dummy hash on an unknown email, to equalise timing
    - raises `ForbiddenError("ACCOUNT_SUSPENDED")` for suspended users
  - `AuthService._issue_refresh(user, family_id: UUID | None) -> tuple[str, RefreshToken]`
  - `set_refresh_cookie(response, raw, expires_at, settings)` and `clear_refresh_cookie(response, settings)` in `auth/router.py`
  - Route `POST /api/v1/auth/login` → `200 TokenResponse` + `Set-Cookie: refresh_token=...; HttpOnly; Path=/api/v1/auth; SameSite=lax; Secure`

- [ ] **Step 1: Write failing tests:**
  - successful login → 200, `expires_in == 900`, the cookie is set with `httponly`, `path=/api/v1/auth`, `samesite=lax`, and the DB holds exactly one `RefreshToken` whose `token_hash == sha256(cookie)`
  - login with an upper-cased email → 200
  - wrong password → 401 `INVALID_CREDENTIALS`; unknown email → the same code and message
  - suspended user → 403 `ACCOUNT_SUSPENDED`
  - a pending provider can log in (200) and `user.provider.approval_status == "pending"`
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5: Commit:** `feat: add login with access token and refresh cookie`

### Task 8: Refresh rotation, reuse detection and logout

**Files:**
- Modify: `app/modules/auth/{repository,service,router}.py`
- Create: `tests/security/test_refresh.py`

**Interfaces:**
- Produces:
  - `AuthService.refresh(raw: str | None) -> TokenPair`:
    - missing, unknown or expired token → `UnauthenticatedError()`
    - a revoked token presented again → revoke every token in its family, then `UnauthenticatedError("REFRESH_TOKEN_REUSED")`
    - suspended user → `ForbiddenError("ACCOUNT_SUSPENDED")`
    - otherwise: revoke the old token, issue a new one in the same family, and set `replaced_by_id`
  - `AuthService.logout(raw: str | None) -> None` (revokes the family; idempotent)
  - `AuthService.revoke_all_for_user(user_id: UUID) -> None`, used later by admin suspension
  - Routes:
    - `POST /api/v1/auth/refresh` → `200 TokenResponse` + new cookie
    - `POST /api/v1/auth/logout` → `204` + cookie cleared

- [ ] **Step 1: Write failing tests:**
  - refresh with a valid cookie → 200 with new access token and new cookie value; the old row has `revoked_at` set and `replaced_by_id` equal to the new row
  - reusing the old cookie after rotation → 401 `REFRESH_TOKEN_REUSED`, and afterwards the *new* cookie also fails (family revoked)
  - no cookie → 401 `UNAUTHENTICATED`
  - an access JWT sent as the cookie value → 401 `UNAUTHENTICATED`
  - an expired refresh row → 401
  - logout → 204, `Set-Cookie` clears it (`Max-Age=0`), then refresh with the old cookie → 401
  - logout with no cookie → 204
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement. Lock the token row with `SELECT ... FOR UPDATE`, so two parallel refreshes can't both rotate.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5: Commit:** `feat: add refresh token rotation, reuse detection and logout`

### Task 9: `GET /me` and `PATCH /me`

**Files:**
- Create: `app/modules/users/{repository,service,router}.py`, `tests/integration/test_me.py`

**Interfaces:**
- Produces:
  - `UpdateMeRequest{name?: str, phone?: str | None}` with `extra="forbid"`; email and password changes are out of scope for this plan
  - `UserService.update_me(user: User, data: UpdateMeRequest) -> User`
  - Routes: `GET /api/v1/me` → `UserOut`; `PATCH /api/v1/me` → `UserOut`

- [ ] **Step 1: Write failing tests:**
  - GET returns the caller and includes `provider` for providers
  - PATCH updates `name` and `phone`
  - PATCH with `{"role": "admin"}` → 422
  - PATCH with `{"email": "x@y.com"}` → 422
  - no token → 401
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5: Commit:** `feat: add current-user profile endpoints`

### Task 10: Forgot and reset password

**Files:**
- Create: `app/core/email.py`, `tests/integration/test_password_reset.py`
- Modify: `app/modules/auth/{schemas,repository,service,router}.py`, `app/main.py` (puts the email sender on `app.state`)

**Interfaces:**
- Produces:
  - `class EmailSender(Protocol)` with `async def send(self, to: str, subject: str, body: str) -> None`
  - `LoggingEmailSender`, which logs `to=mask_email(to)` and the subject only
  - test fixture `outbox: list[tuple[str, str, str]]` via `FakeEmailSender`
  - `ForgotPasswordRequest{email}` and `ResetPasswordRequest{token: str, new_password: str (8–128)}`
  - `AuthService.forgot_password(email) -> None`: if an active user exists, create a `PasswordResetToken` (30-minute expiry) and send `"Use this code to reset your password: <raw>"`
  - `AuthService.reset_password(token, new_password) -> None`:
    - invalid, used or expired token → `UnprocessableError("INVALID_RESET_TOKEN", ...)`
    - on success: set the new hash, mark the token used, and call `revoke_all_for_user`
  - Routes:
    - `POST /api/v1/auth/forgot-password` → `202 {"status": "accepted"}`, always
    - `POST /api/v1/auth/reset-password` → `204`

- [ ] **Step 1: Write failing tests:**
  - forgot for an existing email → 202 and the outbox has 1 message
  - forgot for an unknown email → 202 with an identical body, and the outbox is empty
  - reset with the code from the outbox → 204; login with the new password → 200; the old password → 401; the existing refresh cookie → 401
  - the same code used twice → 422 `INVALID_RESET_TOKEN`
  - an expired code (`expires_at` set in the past) → 422
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5: Commit:** `feat: add password reset flow with pluggable email sender`

### Task 11: Rate limits, body size limit, security headers, CORS

**Files:**
- Create: `app/core/rate_limit.py`, `app/core/middleware.py`, `tests/security/test_limits.py`
- Modify: `app/main.py`, `app/modules/auth/router.py`

**Interfaces:**
- Produces:
  - `limiter: Limiter` (in-memory; disabled when `settings.environment == "test"`, unless the fixture `enable_rate_limits` turns it on)
  - limit decorators:
    - login `5/minute` keyed by `ip + lower(email)`
    - register `5/minute` per IP
    - forgot-password `3/minute` per IP
    - refresh `30/minute` per IP
  - a `RateLimitExceeded` handler that returns `429 RATE_LIMITED` in the envelope with a `Retry-After` header
  - `BodySizeLimitMiddleware(max_bytes=1_048_576)` → `413 PAYLOAD_TOO_LARGE`. The `/provider/tours/{id}/images` path gets 5 MB; Plan 3 adds that route.
  - `SecurityHeadersMiddleware` sets:
    - `X-Content-Type-Options: nosniff`
    - `X-Frame-Options: DENY`
    - `Referrer-Policy: no-referrer`
    - `Strict-Transport-Security` when not local or test
  - `CORSMiddleware` with `allow_origins=settings.cors_origins` and `allow_credentials=True`

- [ ] **Step 1: Write failing tests:**
  - the 6th login attempt in a minute (with `enable_rate_limits`) → 429 `RATE_LIMITED` with a `Retry-After` header
  - a 2 MB JSON body to `/api/v1/auth/register` → 413 `PAYLOAD_TOO_LARGE`
  - `/health` has `X-Content-Type-Options: nosniff`
  - a preflight from `http://localhost:5173` gets `access-control-allow-origin` echoed; one from `http://evil.test` does not
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement. The body-size check uses `Content-Length` when present, otherwise it counts streamed bytes.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5: Commit:** `feat: add rate limits, body size limit, security headers and CORS`

### Task 12: Container, start-up script, admin script, OpenAPI export check

**Files:**
- Create: `backend/Dockerfile`, `backend/entrypoint.sh`, `backend/scripts/create_admin.py`, `backend/scripts/export_openapi.py`, `docs/openapi.json`, `backend/tests/contract/test_openapi_current.py`, `backend/README.md`
- Modify: `.github/workflows/ci.yml`, root `README.md`

**Interfaces:**
- Produces:
  - `export_openapi.py` writes `create_app().openapi()` to `docs/openapi.json` (sorted keys, 2-space indent); `--check` exits 1 if the output differs from the file on disk
  - `create_admin.py` reads `ADMIN_EMAIL`, `ADMIN_PASSWORD` and `ADMIN_NAME` from env, creates the admin (or reports that it already exists) and never prints the password
  - `entrypoint.sh`:
    - waits for the DB (up to 60s, backoff 1, 2, 4…)
    - then runs `alembic upgrade head`
    - then `exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers`

- [ ] **Step 1: Write the failing test** `test_openapi_current.py`. It runs the export in check mode and asserts exit code 0, and asserts that every route under `/api/v1` declares response models for 200/201/204 plus `422`.
- [ ] **Step 2:** Run it. Expected: FAIL (no file yet).
- [ ] **Step 3:** Implement the scripts. The Dockerfile is multi-stage: uv builder → `python:3.12-slim` runtime, non-root user `app`, `EXPOSE 8000`, entrypoint script. Add `uv run python scripts/export_openapi.py --check` and `docker build ./backend` to CI. Write `backend/README.md` covering local setup: compose up, migrate, create admin, run, test.
- [ ] **Step 4:** Run these and expect every one to pass:
  - `uv run python scripts/export_openapi.py`
  - `uv run pytest -q`
  - `docker build -t tpm-api ./backend`
  - `docker compose --profile full up -d`
  - `curl localhost:8000/ready` returns `{"status":"ready"}`
- [ ] **Step 5: Commit:** `chore: add Dockerfile, entrypoint, admin script and OpenAPI check`

---

## Done when

- CI is green on the PR: ruff, mypy, pytest (real Postgres), the OpenAPI check and the docker build.
- Every Review Focus line has a passing test.
- `docker compose --profile full up` serves `/docs` and the full auth flow works by hand: register → login → `/me` → refresh → logout.
