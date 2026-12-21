# API Gateway — Design

Date: 2026-12-21 · Status: **approved 2026-12-21 with all §16 defaults** · Repo: `ARasheed21/tour-packages-marketplace` (main at `c7e88d7`)

One front door for the API that is robust and that another project can reuse: identity and auth, rate limits, security, reliability, observability, routing and versions. It is built in two layers on free hosting with no card: the **edge** (the Cloudflare Worker that already serves the website) and a **gateway package** inside the FastAPI app. No standalone gateway server.

---

## 1. Intent and why

Most gateway pieces already exist, but they are spread over `app/core/*`, `app/core/deps.py`, `modules/auth` and the Worker, each written for one need. That has four costs:

1. **Not reusable.** Rate limits are constants in `core/rate_limit.py`, auth is tied to the `User` model, and the access log, client address and body limit each have their own middleware with their own settings. Another project would have to pick through the code.
2. **Gaps a real business will hit.** No Google login, no way to see or end one session, no API keys for machines (the tick uses a single static `JOBS_TOKEN`), no generic idempotency (bookings and media each built their own), no timeouts or load shedding on incoming requests, no circuit breaker on outgoing calls (email, and soon Google and payments), no API version or deprecation story.
3. **The edge does almost nothing.** The Worker passes `/api/*` on and adds the visitor's address. Abuse still wakes the free Railway server and spends its hours, and the Railway address is public, so anyone can skip the Worker.
4. **Limits are in memory.** A deploy resets them, which is fine on one instance but should be a stated choice with a swap ready.

### What exists today (`main` at `c7e88d7`)

| Part | Where | What it does |
| --- | --- | --- |
| Request id + access log + metrics | `core/request_id.py`, `core/metrics.py` | `X-Request-ID` (accepted if valid, else `req_<uuid7>`), one structlog line per request, Prometheus counters, 500 envelope that keeps the id. `/metrics` behind `METRICS_TOKEN`. |
| Client address | `core/middleware.py::ClientIpMiddleware` | Trusts `X-Visitor-IP` only with the right `X-Proxy-Secret`, else Railway's header. One value or none. |
| Body limit | `BodySizeLimitMiddleware` | 1 MB JSON, per-path overrides, counts chunked bodies. |
| Security headers | `SecurityHeadersMiddleware` | nosniff, `X-Frame-Options: DENY`, `Referrer-Policy`, HSTS when hosted. |
| CORS | `CORSMiddleware` in `main.py` | `CORS_ORIGINS` (empty: same-origin website). |
| Rate limits | `core/rate_limit.py` | `limits` library, fixed window, in memory, 16 named limits, per IP (IPv6 /64) or per user/email, `429 RATE_LIMITED` + `Retry-After`. |
| Access tokens | `core/security.py`, ADR 0003 | HS256 JWT, 15 min, `sub/role/ver/type/iat/exp/jti`, one secret, no `kid`, `iss` or `aud`. |
| Refresh | `modules/auth/service.py` | Opaque, hashed, `HttpOnly` cookie on `/api/v1/auth`, rotated, family revoked on reuse, short grace for tabs. 30 days. |
| Who is calling | `core/deps.py` | `get_current_user` loads the user each request (suspension and `token_version` work at once); `require_roles`, `ApprovedProvider`. |
| Passwords | `core/security.py` | Argon2 in one worker thread, at most 8 waiting, then `503 SERVER_BUSY`. |
| Idempotency | bookings, media | Own unique key per table; bookings forever, media 1 hour. |
| Outgoing calls | `core/email.py` | httpx with fixed timeouts, provider fallback; no breaker. |
| Edge | `frontend/worker/index.ts` | Passes `/api/*` to Railway, strips spoofed headers, adds `X-Visitor-IP` + `X-Proxy-Secret`, 502 if unreachable. Pages have a strict CSP (`public/_headers`). |
| Machine access | `JOBS_TOKEN`, `METRICS_TOKEN` | Static bearer secrets in settings. |

## 2. Goals, non-goals, anti-goals

**Goals**

- G1. A **gateway package** (`backend/app/gateway/`) that owns the request pipeline: context and request id, client address and edge trust, security headers, CORS, size and shape limits, load shedding, timeouts, rate limits, idempotency, versions, error envelope, metrics and access log. It imports nothing from the marketplace; the app plugs in through small ports. A boundary test keeps it that way.
- G2. **Identity**: one `Principal` for every caller (user, API key, service), JWT key ring with `kid` for rotation without logging everyone out, visible sessions that a user can end one by one, **Google sign-in**, and **API keys** with scopes for machines.
- G3. An **edge layer** in the existing Worker: path and method allowlist, header hygiene, early size check, coarse per-address limits with Cloudflare's free rate-limit binding, an address block list fed by the API, request ids born at the edge, timeouts and a safe retry while Railway wakes, short caching of public catalog pages, and Turnstile on the forms bots like.
- G4. **Robust by default**: every incoming request has a deadline, every outgoing call has a timeout, retries only where safe, a breaker on each outside service, and `503 + Retry-After` instead of a pile-up.
- G5. **Same behaviour for the website**: the browser contract (one address, refresh cookie, error envelope) does not change, except new error codes and the Google button.

**Non-goals**

- A standalone gateway (Kong, Tyk, KrakenD, Envoy, APISIX): each is a server to host, with no free no-card place to run it, and it would duplicate what the app does with full knowledge of users.
- Redis or any paid store. MFA and passkeys (they fit later on the `Principal`/session model). Being an OAuth provider for other apps. GraphQL. Multi-region.
- Cloudflare WAF and rate-limit **rules**: they need a zone (own domain). The website is on `workers.dev`. §13 notes what changes with a domain.
- Email verification for password sign-ups (Q10).

**Anti-goals**

- No auth decisions only at the edge. The API stays the real guard; the edge is a filter that saves the server's hours. Anything the edge checks, the API checks again.
- No personal data in logs or metrics labels (as today). Addresses go to the audit log only.
- No breaking change for the website between phases.

## 3. Constraints

- Free and no card: Railway (API, one instance), Neon Postgres, Cloudflare Workers Free, GitHub Actions. Workers Free: 100,000 requests a day, 10 ms CPU per request, 50 subrequests; static assets do not count. Durable Objects on Free are SQLite only (100,000 requests/day). KV Free: 1,000 writes a day. The rate-limit binding works on Free, but its counts are per Cloudflare location and approximate, and its period is 10 or 60 seconds only.
- Google sign-in needs a Google Cloud project and OAuth client: free, no billing account for the basic `openid email profile` scopes.
- Turnstile Free: 20 widgets, unlimited checks, no card.
- One Railway instance today, so in-memory limits and breakers are exact. The ports allow Postgres-backed storage when a second instance comes.
- Lock order, layering, error envelope, `RequestModel`, generated docs and contract rules from earlier designs all still apply.
- Ahmed's PC: C: nearly full; local Postgres 17 on 5433; Docker broken. The Worker's tests run with vitest as today.

## 4. Options compared

| Option | For | Against | Verdict |
| --- | --- | --- | --- |
| **A. Standalone gateway** (Kong/KrakenD on a free host) | Feature-rich, language-neutral | Another server, no free no-card host, cold starts twice, auth would still need the user table | No |
| **B. Edge only** (all in the Worker) | Stops abuse before Railway | 10 ms CPU, no database, approximate limits; tokens and roles need the user row anyway | No |
| **C. App only** (package in FastAPI) | Full knowledge, exact, easy to test | Every bad request still wakes Railway | Not enough alone |
| **D. Edge filter + gateway package** | Cheap rejection at the edge, exact rules in the app, both reusable | Two places to keep in step | **Chosen** |

Inside the package: **write our own thin layer on Starlette ASGI middleware + FastAPI dependencies**, reusing `limits`, `pyjwt[crypto]`, `httpx`, `structlog`, `prometheus_client` (all already installed). `slowapi` (suggested in the helper-services research) only wraps `limits` with decorators and global state, and its key functions don't know our `Principal`; we already use `limits` directly. `Authlib` is not needed for Google: verifying an ID token is PyJWT + Google's JWKS, about 60 lines that we test fully.

## 5. Architecture

```
Browser ──► Cloudflare Worker (edge)                    ──► Railway: FastAPI
            1 allowlist path/method                          gateway pipeline (outer → inner)
            2 strip spoofable headers                        1 RequestContext  id, timing, log, metrics, 500 envelope
            3 request id (edge-born)                         2 ClientAddress   edge trust / host header
            4 block list (from API, cached 60 s)             3 OriginLock      report | enforce (direct calls)
            5 size check (Content-Length)                    4 BlockList       same list as the edge
            6 rate-limit binding per address                 5 SecurityHeaders + CORS + TrustedHost
            7 cache public GETs (s-maxage)                   6 RequestShape    body size, content type, query/header size
            8 fetch with timeout, retry GET once              7 LoadShedder     max in flight → 503
            9 JSON error envelope for its own refusals        8 Deadline        per-route budget → 504
                                                             9 Router → deps: authenticate → require → rate_limit → idempotent
                                                             outbound: ResilientClient (timeouts, retry, breaker)
```

Package layout (`backend/app/gateway/`, no `app.*` imports outside the package):

| Module | Owns |
| --- | --- |
| `config.py` | `GatewayConfig` (frozen dataclass, built by the app from `Settings`) |
| `install.py` | `install_gateway(app, config, ports)`: adds middleware in the right order, exception handlers, `/metrics`, version routes |
| `context.py` | request id, `traceparent`, timing, access log, metrics, unhandled → 500 |
| `client.py` | client address, edge trust (secret ring), trusted host |
| `protect.py` | origin lock, block list, security headers, request shape, load shedder, deadline |
| `ratelimit.py` | `RatePolicy`, keys, stores (memory, Postgres), `rate_limit()` dependency, headers |
| `idempotency.py` | `idempotent()` dependency + response replay, store port |
| `identity/` | `Principal`, token key ring, `authenticate`, `require`, API keys, Google verifier (G2) |
| `outbound.py` | `ResilientClient`, `CircuitBreaker`, retry policy (used by email, Google, Turnstile) |
| `versions.py` | API versions, deprecation and sunset headers |
| `errors.py` | the error envelope and the gateway's error codes (merged into the catalog) |
| `ports.py` | protocols the app implements (below) |

Ports (implemented in `app/integrations/gateway.py`):

```python
class PrincipalLoader(Protocol):      # token claims → live caller, or None (deleted)
    async def load_user(self, subject: UUID, session_id: UUID | None) -> UserFacts | None
class ApiKeyStore(Protocol):          # hash → key facts; touch last_used (throttled)
class IdempotencyStore(Protocol):     # begin / finish / get (Postgres implementation in the package)
class BlockListSource(Protocol):      # current blocked networks (cached 60 s)
class AuditSink(Protocol):            # record(action, actor, facts) — the audit service's record()
class HumanCheck(Protocol):           # verify(token, address) → bool (Turnstile in G3)
```

`UserFacts` is a small frozen record (`id, role, status, token_version, approved`) so the package never sees the ORM `User`. The app keeps `CurrentUser`, `AdminUser`, `ApprovedProvider` as thin adapters over `Principal`, so the 25 routers change only their imports.

## 6. The pipeline in detail (G1)

### 6.1 Request context and observability

- **Request id**: keep the current rule (accept `X-Request-ID` matching `[A-Za-z0-9._-]{1,64}`, else `req_<uuid7>`). Behind the edge the Worker always sends one, so one id covers edge log, API log, audit entry and error body. Echoed on every response, including the edge's own refusals.
- **Trace context**: accept or start a W3C `traceparent`; log `trace_id`. No tracing backend now; the field makes one easy later (OpenTelemetry is a later option, not a dependency).
- **Access log** (one JSON line): `request_id, trace_id, method, route (template), status, duration_ms, bytes_in, bytes_out, principal_kind, user_id | api_key_id, session_id, version, rate_limited, shed, timed_out, idempotent_replay, edge (bool)`. Never the address, email, query values or bodies.
- **Metrics** (`/metrics`, token or `metrics:read` key): existing counters and the `http_request_duration_seconds` histogram, plus an `http_in_flight` gauge, `gateway_rejections_total{reason}` (rate_limited, shed, timeout, blocked, too_large, origin, unsupported_type), `idempotency_replays_total`, `outbound_requests_total{service,outcome}`, `circuit_state{service}`. Labels take known values only.
- `Server-Timing: app;dur=…` on responses (no secrets), so the browser's network tab shows API time vs edge time.

### 6.2 Client address and edge trust

- `ClientIpMiddleware` moves in unchanged in behaviour, plus a **secret ring**: `EDGE_SECRETS` = current and previous (comma list), so the secret can change without downtime (set new in Railway, then in Cloudflare, then drop old). `PROXY_SECRET` stays as an alias.
- The request is marked `edge=True` when the secret matched. That flag feeds the origin lock and the log.
- `TrustedHostMiddleware` with `ALLOWED_HOSTS` (Railway host, localhost, test).

### 6.3 Origin lock (direct calls that skip the edge)

The Railway address is public. Mode `ORIGIN_LOCK = off | report | enforce`:

- `report` (G1 default when hosted): direct `/api/*` calls are logged and counted (`gateway_rejections_total{reason="origin",mode="report"}`) but served.
- `enforce` (switched on in G3): direct `/api/*` calls without the edge secret or a valid API key get `403 EDGE_REQUIRED`. Always open directly: `/health`, `/ready`, `/metrics` (token), `/internal/*` (token/key), `/docs`, `/openapi.json`. The Worker also serves `/docs` and `/openapi.json` from the website address, so "Try it out" works through the edge (Q7).

### 6.4 Block list

- Table `gateway_blocks(id, network cidr, reason, created_by, created_at, expires_at)`. Admin routes `GET/POST/DELETE /api/v1/admin/blocks`; admin website page "Blocked addresses" (G3, small).
- In the API: checked right after the client address, `403 BLOCKED` (same body for every reason). Cached in memory for 60 s.
- For the edge: `GET /internal/edge-config` (edge secret only) returns `{blocks: [...cidrs], version}`; the Worker caches it 60 s (§8).
- Automatic temporary blocks: an address that hits rate limits on auth routes more than N times in an hour gets a 1-hour block (`reason="auto"`), audited. Default N = 20 (Q8 neighbour; left to the builder within that).

### 6.5 Security headers, CORS, request shape

- Headers on every API answer: today's set plus `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`, `Cross-Origin-Resource-Policy: same-site`, `Cache-Control: no-store` unless the route sets its own (public catalog sets `public, s-maxage=60`, §8.5).
- CORS: unchanged rules, owned by the package; in `hosted`, origins must be `https` (already checked).
- Request shape (`RequestShape`): body limits (today's middleware, per-route table), `415 UNSUPPORTED_MEDIA_TYPE` for a body that is not `application/json` on JSON routes (uploads declare their own), URL ≤ 2 KB, query parameters ≤ 50, header block ≤ 16 KB, methods allowlist.

### 6.6 Load shedding and deadlines

- **Load shedder**: at most `MAX_IN_FLIGHT` requests (default 64) inside the app; over it, `503 SERVER_BUSY` + `Retry-After: 2` at once. Health and metrics are exempt. Protects the small database pool (today's Argon2 queue idea, for everything).
- **Deadline**: each request has a budget (default 15 s; routes can declare their own, e.g. tick 55 s, audit verify 30 s). Over it: `504 TIMEOUT`, the handler is cancelled, the DB session rolls back. Postgres also gets `statement_timeout` = budget − 1 s per connection checkout, so a slow query does not outlive its request.
- DB pool wait is already capped (`pool_timeout` 10 s); the gateway turns that timeout into `503 SERVER_BUSY` + `Retry-After` instead of a 500.

### 6.7 Rate limits

Declared, not hard-coded:

```python
LOGIN = RatePolicy("login", "5/minute", key=Key.ip_and("email"))
BOOKING_CREATE = RatePolicy("booking-create", "10/minute", key=Key.principal)
@router.post(..., dependencies=[rate_limit(BOOKING_CREATE)])
```

- **Keys**: `ip` (IPv4, IPv6 /64, as today), `principal` (user id or API key id), `ip_and(field)` (from the parsed body, e.g. email, lowercased), `global`. A policy may list several limits (burst and sustained, e.g. `10/minute;100/hour`).
- **Default policies** for all `/api/*`: anonymous 300/minute per address, signed-in 600/minute per principal, writes 120/minute per principal. Route policies add to these. The 16 existing named limits become policies with the same numbers, so behaviour does not change.
- **Algorithm**: `limits` moving window for the small auth limits (exact), fixed window for the defaults (cheap).
- **Stores**: `memory` (default, single instance) and `postgres` (an `UNLOGGED` counter table with `INSERT … ON CONFLICT … RETURNING`, for more than one instance). Chosen by `RATE_LIMIT_STORE` (Q2). If the store fails, limits **fail open** and a metric and an alert fire: a broken limiter must not take the site down.
- **Headers**: `RateLimit-Policy` and `RateLimit` (IETF draft fields: limit, remaining, reset) on limited routes; `Retry-After` on 429. Body: the existing `RATE_LIMITED` envelope.
- API keys can carry their own quota (`rate_per_minute`), used instead of the default.

### 6.8 Idempotency (generic)

`idempotent(scope="bookings.create", ttl=24h)` dependency for POST routes:

1. No `Idempotency-Key` header: run normally (or `400 IDEMPOTENCY_KEY_REQUIRED` if the route says `required=True`).
2. Key seen, same principal, same request hash (method + route + canonical JSON body), finished: **replay** the stored status, body and safe headers, with `Idempotent-Replayed: true`.
3. Same key, different hash: `422 IDEMPOTENCY_KEY_REUSED`.
4. Same key, still running: `409 IDEMPOTENCY_IN_PROGRESS` + `Retry-After: 1`.
5. Handler fails with 5xx: the record is dropped, so the client may retry. 4xx answers are stored (they are the answer).

Table `idempotency_records(principal, scope, key, request_hash, state, status, body jsonb, headers jsonb, locked_until, created_at, expires_at)`, primary key `(principal, scope, key)`. The begin step is one `INSERT … ON CONFLICT DO NOTHING` in its **own** short transaction, so the business transaction is unchanged. Cleanup: tick job `idempotency_cleanup`. The existing per-table keys in bookings and media stay as the database's last line; the gateway adds replay of the exact answer (Q12 lists the routes).

### 6.9 Outgoing calls (`ResilientClient`)

One wrapper around `httpx.AsyncClient` per outside service (`email.gmail_script`, `email.mailjet`, `google.jwks`, `turnstile`, later payments):

- **Timeouts** always set: connect 3 s, read per service, total budget.
- **Retries** only for safe calls (GET, or a POST the service says is idempotent): up to 2, exponential backoff with full jitter, honours `Retry-After`, never past the caller's deadline.
- **Circuit breaker** per service: opens after 5 failures in 30 s, stays open 30 s, then lets one trial call through (half-open). While open, calls fail fast with `UpstreamUnavailable`; the email sender already falls back to the next provider, so a dead provider is skipped at once.
- **Bulkhead**: at most N concurrent calls per service (default 4).
- Metrics and a log line per call (service, outcome, ms; no URL query or body).

### 6.10 Versions and routing

- `/api/v1` stays. `versions.py` holds `ApiVersion("v1", status="current")`. A version or a single route can be marked `deprecated(sunset="2027-06-30", link="/docs/changes#…")`; its answers then carry `Deprecation`, `Sunset` and `Link` headers, and the access log counts calls, so we know who still uses it.
- Unknown `/api/vN/...`: `404 NOT_FOUND` in the envelope (not Starlette's plain text).
- Each version gets its own OpenAPI document when v2 exists; until then nothing changes.
- Routers keep being included by the app; the package adds a check at start-up that every `/api/*` route has a rate-limit class (default or own) and an auth decision (public, or `authenticate`), so a forgotten guard fails CI (extends `scripts/access_matrix.py`).

## 7. Identity (G2)

### 7.1 Principal

```python
@dataclass(frozen=True)
class Principal:
    kind: Literal["user", "api_key", "service"]
    id: UUID
    role: str | None            # user only
    scopes: frozenset[str]      # api_key/service; users get none (roles rule)
    session_id: UUID | None     # user only
    auth_method: Literal["password", "google", "api_key", "token"]
```

`authenticate` reads `Authorization: Bearer <jwt>` or `Authorization: ApiKey <key>` (also `X-API-Key`), checks it, loads live facts through `PrincipalLoader` (suspension and `token_version` keep working at once), sets `request.state.principal` for the log and audit. Guards: `require(roles={...})`, `require(scopes={...})`, `require(approved_provider=True)`. Roles stay `admin | provider | traveler`, checked on the database row as today.

### 7.2 Access tokens: key ring

- `JWT_KEYS`: a JSON list of `{kid, secret, status: current|accepting}`. Tokens are signed with the current key and carry `kid`; any `accepting` key verifies. Rotation: add a new key as accepting, deploy, make it current, wait 15 min, drop the old one. Nobody is signed out. `JWT_SECRET` stays as a one-key ring (`kid="k0"`) so nothing breaks.
- New claims: `iss` (`tpm-api`), `aud` (`tpm-web`), `sid` (session id). Checked with 30 s leeway. Algorithms fixed to `HS256` in the verifier (no `alg` from the token is trusted). Asymmetric keys (EdDSA) are a later option for when another service must verify tokens without the secret (Q6).

### 7.3 Sessions

A session is today's refresh-token family, now with its own row:

`auth_sessions(id = family_id, user_id, auth_method, created_at, last_used_at, expires_at (absolute), revoked_at, user_agent_summary, ip_prefix)` — `user_agent_summary` is "Chrome on Windows", `ip_prefix` is the /24 or /48 (enough to recognise, not to locate; covered by the 90-day IP retention).

- Idle limit stays 30 days (refresh token); new **absolute** limit 90 days (Q11): after that, sign in again.
- Access tokens carry `sid`. Ending a session (`revoked_at`) works within one request, because `PrincipalLoader` checks it (one indexed lookup in the same query as the user).
- API: `GET /api/v1/auth/sessions` (current one marked), `DELETE /api/v1/auth/sessions/{id}`, `POST /api/v1/auth/sessions/end-others`. Admin: end all sessions of a user (exists as suspension; add an explicit action).
- Website: Account → "Where you're signed in".

### 7.4 Google sign-in

Flow (Google Identity Services, no redirect, works with the SPA and the same-origin cookie):

1. The website shows the "Sign in with Google" button (GIS script). Google returns an **ID token** (`credential`) to the page, with a `nonce` we generated and also stored in a short `HttpOnly` cookie.
2. `POST /api/v1/auth/google {credential}` (rate-limited like login).
3. The API verifies: signature against Google's JWKS (`https://www.googleapis.com/oauth2/v3/certs`, cached per its `Cache-Control`, fetched through `ResilientClient`), `alg=RS256`, `iss ∈ {accounts.google.com, https://accounts.google.com}`, `aud = GOOGLE_CLIENT_ID`, `exp`/`iat` with 60 s leeway, `nonce` equals the cookie, `email_verified = true`.
4. Find `user_identities(provider="google", subject=sub)`:
   - **Found** → sign in that user (same checks as password login: suspended → 403).
   - **Not found, no account with that email** → create a **traveler** with no password (`password_hash` becomes nullable), `email_verified_at = now`, link the identity, sign in (Q4).
   - **Not found, an account with that email exists** → `409 ACCOUNT_EXISTS_LINK_REQUIRED`: the person signs in with their password once and links Google from Account (Q3). This blocks the "someone registered your email first" takeover, since we do not verify emails of password sign-ups.
5. Answer is the normal `TokenResponse` + refresh cookie; session `auth_method="google"`.

Also: `POST /auth/identities/google` (signed in; link), `DELETE /auth/identities/google` (refused if it is the only way in and no password is set), `GET /auth/identities`. A Google-only user can set a password through "forgot password". Key on `sub`, never on email; store the email seen at link time for display only. Audit: `auth.google_login`, `auth.identity_linked`, `auth.identity_unlinked`, `auth.session_ended`.

Website CSP (`public/_headers`) gains `script-src https://accounts.google.com/gsi/client`, `frame-src https://accounts.google.com/gsi/`, `connect-src https://accounts.google.com/gsi/`, `style-src https://accounts.google.com/gsi/style`.

Setup for Ahmed (G2, all free, no card): a Google Cloud project, OAuth consent screen (External, scopes `openid email profile` only, which need no Google review), a Web client with the website address and `http://localhost:5173` as JavaScript origins. `GOOGLE_CLIENT_ID` in Railway and as a public build variable for the website. Task G2.1 is a spike to confirm `*.workers.dev` is accepted as an origin and consent screen domain; if not, Google login waits for a custom domain and the rest of G2 goes ahead.

### 7.5 API keys

For machines, not people: the tick, metrics scraping, later partners.

- Format: `tpm_<env>_<8-char prefix>_<32-byte secret>` (`env` = `live` or `test`). Stored: prefix + SHA-256 of the whole key (keys are long random values, so a slow hash is not needed); shown once at creation. Looked up by prefix, compared in constant time.
- Table `api_keys(id, name, prefix unique, key_hash, scopes text[], owner_user_id null, rate_per_minute null, created_by, created_at, last_used_at, expires_at null, revoked_at)`. `last_used_at` written at most once a minute per key.
- Scopes now: `jobs:run`, `metrics:read`, `edge:config` (Q5). Routes declare `require(scopes={"jobs:run"})`. Admin routes `POST/GET/DELETE /api/v1/admin/api-keys`, admin page "API keys". All audited.
- `JOBS_TOKEN` and `METRICS_TOKEN` keep working until the GitHub `jobs.yml` secret is switched to a key; then they are removed in a later clean-up (Q5).

## 8. Edge layer (G3)

The Worker grows from one function into `frontend/worker/edge/` with one small step per file and a test per step. Budget: well under 10 ms CPU per request (no crypto beyond what `fetch` does; block-list check is a CIDR match over a short list).

1. **Allowlist**: `run_worker_first` stays `/api/*`, plus `/docs`, `/openapi.json` (§6.3). Methods `GET HEAD POST PUT PATCH DELETE OPTIONS`; other → `405`.
2. **Header hygiene**: drop `X-Visitor-IP`, `X-Proxy-Secret`, `X-Edge-*`, `Forwarded`, `X-Forwarded-*` from the visitor; set `X-Visitor-IP`, the edge secret, `X-Request-ID` (edge-born `req_…` unless a valid one came), `X-Edge-Colo`.
3. **Block list**: from `GET /internal/edge-config`, kept in the isolate and in the Cache API for 60 s; if the API is down, the last copy is used (fail open). Blocked → `403 BLOCKED` envelope.
4. **Size**: `Content-Length` over 1 MB on `/api/*` → `413` (the API checks again while streaming).
5. **Rate limits** (Cloudflare `ratelimits` binding, free): `EDGE_GENERAL` 600 / 60 s per address (well above the API's own 300, only to stop floods), `EDGE_AUTH` 30 / 60 s per address on `/api/v1/auth/*`. Approximate and per location, which is fine for a flood guard; the exact limits stay in the API. Over → `429 RATE_LIMITED` + `Retry-After: 60` in the API's envelope.
6. **Timeout and retry**: `fetch` with a 30 s abort; `GET`/`HEAD` retried once after 500 ms on a network error, 502 or 503 (Railway waking); never a retry for other methods. Failure → `502 UPSTREAM_UNAVAILABLE` / `504 UPSTREAM_TIMEOUT` envelope with the request id.
7. **Cache**: public catalog `GET`s (tours list, tour page, destinations, categories, public reviews) answered by the API with `Cache-Control: public, s-maxage=60, stale-while-revalidate=300` and no `Authorization` on the request are stored in the Cache API per URL. Anything with `Authorization`, a cookie on `/auth`, or a non-GET is never cached. Saves Railway hours and Neon compute (Q9).
8. **Turnstile** (G3): invisible widget on Register, Forgot password, and on Login after 3 failed tries in the tab (Q8). The form sends the token as `X-Human-Check`; the API's `HumanCheck` port verifies it with Turnstile's siteverify through `ResilientClient`. If Turnstile is down (breaker open), the check is skipped and the stricter auth rate limit applies (fail open, logged). Keys: `TURNSTILE_SITE_KEY` (public, website build) and `TURNSTILE_SECRET` (Railway).
9. **Log**: one `console.log` JSON line per API request (request id, route group, status, ms, colo, cache hit, limited); Workers observability is already on.

Over the free 100,000 Worker requests a day, Cloudflare answers `/api/*` with error 1027 while pages and files still load (assets are free). That is the ceiling to watch on the status report; the cache in step 7 keeps it far away.

When the origin lock is enforced (end of G3), the Worker is the only way to `/api/*` for browsers. GitHub's tick switches to an API key and keeps calling Railway directly.

## 9. Data model (migrations)

| Phase | Migration | Tables / columns |
| --- | --- | --- |
| G1 | `0018_gateway` | `idempotency_records`; `gateway_blocks`; `rate_limit_counters` (UNLOGGED, used only with `RATE_LIMIT_STORE=postgres`) |
| G2 | `0019_identity` | `auth_sessions` (backfilled from active refresh families: `created_at` = oldest token, `last_used_at` = newest, `auth_method='password'`, `expires_at` = created + 90 d); `user_identities(provider, subject, user_id, email_at_link, created_at, last_used_at)` unique (provider, subject); `api_keys`; `users.password_hash` nullable with check `password_hash IS NOT NULL OR EXISTS identity` enforced in the service; `users.email_verified_at` |
| G3 | none | (block list and keys exist) |

All new personal fields (`ip_prefix`, `user_agent_summary`) follow the audit retention job (90 days), extended to these tables.

## 10. Errors (added to the catalog)

`EDGE_REQUIRED` 403, `BLOCKED` 403, `UNSUPPORTED_MEDIA_TYPE` 415, `TIMEOUT` 504, `UPSTREAM_UNAVAILABLE` 502, `UPSTREAM_TIMEOUT` 504, `IDEMPOTENCY_KEY_REQUIRED` 400, `IDEMPOTENCY_KEY_REUSED` 422, `IDEMPOTENCY_IN_PROGRESS` 409, `ACCOUNT_EXISTS_LINK_REQUIRED` 409, `GOOGLE_TOKEN_INVALID` 401, `IDENTITY_ALREADY_LINKED` 409, `LAST_SIGN_IN_METHOD` 409, `HUMAN_CHECK_FAILED` 403, `INSUFFICIENT_SCOPE` 403, `SESSION_ENDED` 401. Existing `RATE_LIMITED`, `SERVER_BUSY`, `UNAUTHENTICATED`, `TOKEN_EXPIRED`, `REFRESH_TOKEN_REUSED` keep their meaning. The website maps the new ones to messages in `api/errors.ts`.

## 11. Settings (new; all with safe defaults)

`EDGE_SECRETS` (alias `PROXY_SECRET`), `ORIGIN_LOCK` (`off` local, `report` hosted), `ALLOWED_HOSTS`, `MAX_IN_FLIGHT` 64, `REQUEST_BUDGET_SECONDS` 15, `RATE_LIMIT_STORE` `memory`, `JWT_KEYS` (fallback `JWT_SECRET`), `JWT_ISSUER`, `JWT_AUDIENCE`, `SESSION_ABSOLUTE_DAYS` 90, `GOOGLE_CLIENT_ID` (empty: Google off, route answers 404), `TURNSTILE_SECRET` (empty: check off). Website build: `VITE_GOOGLE_CLIENT_ID`, `VITE_TURNSTILE_SITE_KEY`. Worker: `EDGE_SECRET` secret (today's `PROXY_SECRET`), rate-limit bindings in `wrangler.jsonc`.

## 12. Security review points

- Header spoofing: visitor-sent trust headers are stripped at the edge and ignored by the API without the secret (tests exist; extended to the ring).
- Token confusion: fixed algorithms per verifier (HS256 ours, RS256 Google), `type`, `iss`, `aud` checked; Google tokens can never be used as our access tokens and back.
- Account takeover through Google: no auto-link to an existing email (Q3); key on `sub`.
- API keys: hashed, prefix lookup, constant-time compare, scopes, expiry, revocation, audit, never logged (the log has `api_key_id`).
- Idempotency: records are per principal, so one user cannot replay another's answer; bodies stored are what that principal already received.
- Fail-open choices (limiter store, Turnstile outage, edge block list) are deliberate: availability over strictness, each with a metric and alert. Fail-closed: auth, scopes, origin lock in `enforce`, body size.
- Threat model gets new sections: edge bypass, key leakage, Google linking, idempotency abuse, load shedding.

## 13. Reuse kit (how another project adopts it)

Copy `backend/app/gateway/` and `frontend/worker/edge/`. Implement the ports (about 80 lines: `PrincipalLoader`, `ApiKeyStore` (or use the package's SQLAlchemy one), `BlockListSource`, `AuditSink`, `HumanCheck`), build `GatewayConfig` from settings, call `install_gateway(app, config, ports)`, and use `authenticate`, `require`, `rate_limit`, `idempotent` on routes. `docs/gateway/README.md` holds the checklist, `docs/gateway/schema.sql` the tables for a fresh project, and an ADR (`0010-api-gateway.md`) records the two-layer choice. With an own domain later: move the coarse limits and the block list into free Cloudflare WAF rules on the zone and keep the Worker steps as a fallback.

## 14. Delivery order (becomes the plan)

| Phase | PR | Content | Website change |
| --- | --- | --- | --- |
| **G1** | `feat/gateway-g1-package` | Package + ports; move request id, client address, headers, body limit, CORS, rate limits, metrics into it; origin lock (`report`), block list (API side), request shape, load shedder, deadlines + `statement_timeout`, rate-limit policies + stores + headers, generic idempotency, `ResilientClient` used by email, versions + deprecation, start-up route check, migration 0018, docs. Behaviour for the website unchanged. | New error messages only |
| **G2** | `feat/gateway-g2-identity` | `Principal`, key ring, `iss/aud/sid`, sessions (+ backfill), absolute lifetime, Google sign-in + linking, API keys + scopes + admin page, tick and metrics accept keys, migration 0019. | Google button, Account → sign-in methods + sessions, Admin → API keys |
| **G3** | `feat/gateway-g3-edge` | Worker edge steps, rate-limit bindings, edge config route, block list page, Turnstile, public GET caching, `/docs` through the site, switch `jobs.yml` to an API key, then `ORIGIN_LOCK=enforce`. | Turnstile on forms, Admin → Blocked addresses |

Each phase: one PR, CI green, Claude merges after Ahmed's go on a card, then stop for Ahmed to test. New thread per phase.

## 15. Testing

- **Unit**: each middleware alone on a tiny Starlette app (no marketplace) — this is also the proof the package is reusable. Rate-limit keys and stores (memory and Postgres), window maths, header values. Idempotency state machine incl. concurrent begin. Breaker states with a fake clock. Key ring rotation. Google verifier with our own RSA key and a fake JWKS (wrong `aud`, `iss`, expired, unverified email, wrong nonce, `alg=none`, HS256-with-public-key confusion, unknown `kid` → one JWKS refresh then fail).
- **Contract**: boundary test (gateway imports nothing from `app.*`); every `/api` route has an auth decision and a limit class; error catalog and OpenAPI regenerated.
- **Integration**: existing suites unchanged and green (the strongest check that G1 moves code without changing behaviour); origin lock report/enforce; block list; deadline cancels and rolls back; load shedder; idempotent booking replay; sessions list/end; Google sign-in paths incl. 409 link-required; API key on tick and metrics; session backfill migration on a copy of production data.
- **Worker**: vitest per edge step (spoofed headers dropped, request id, block list cache and fail-open, size, binding mocked, retry only for GET, cache only for anonymous GET).
- **E2E (Playwright)**: login, refresh, sessions page, Turnstile with Cloudflare's test keys; the Google button is covered by a stubbed GIS script in E2E and by Ahmed's manual test live.
- **Load smoke**: `scripts/load_smoke.py` (httpx, 200 concurrent) against local: no 500s, sheds with 503, p95 recorded in the PR.

## 16. Questions for Ahmed (each has a default)

- **Q1. Where the package lives.** *Default: inside this repo as `backend/app/gateway/`*, kept independent by a test, copied into other projects (like audit and media). Alternative: its own repo published as a pip package (more work to version; worth it only once a second project exists).
- **Q2. Rate-limit storage.** *Default: memory* (one instance; a deploy resets counts). Alternative: Postgres from day one (exact across deploys, a few ms and some Neon compute per limited request).
- **Q3. Google account with an email that already has a password account.** *Default: refuse and ask to sign in with the password once, then link from Account* (safe without email verification). Alternative: link automatically when Google is authoritative for the email (smoother, but a takeover risk until we verify emails).
- **Q4. New accounts through Google.** *Default: travelers only*; providers register with the form (business details), then link Google. Alternative: ask "traveler or provider?" after Google and collect provider details.
- **Q5. API keys.** *Default: for our own machines only (tick, metrics, edge config)*, and switch `jobs.yml` from `JOBS_TOKEN` to a key in G3. Partner keys later.
- **Q6. Token signing.** *Default: keep HS256 with a key ring and `kid`.* Alternative: EdDSA key pair now (only useful when another service must check tokens itself).
- **Q7. Direct calls to the Railway address.** *Default: report in G1, enforce in G3*, with `/docs` and `/openapi.json` also served through the website address. Alternative: never enforce.
- **Q8. Turnstile.** *Default: on Register and Forgot password always, on Login after 3 failed tries.* Alternative: everywhere, or not at all.
- **Q9. Edge caching of public pages' data for 60 s.** *Default: yes* (a new tour or price shows up to a minute late). Alternative: no caching.
- **Q10. Email verification for password sign-ups.** *Default: not in this work* (a small later phase; Q3's default keeps us safe meanwhile).
- **Q11. Sessions.** *Default: sessions page for everyone, 30 days idle, 90 days absolute.* Alternative: no absolute limit (as today).
- **Q12. Idempotent routes.** *Default: booking create, media upload create, review create, problem report, admin announcement.* Others can opt in later.

## 17. Left to the builder

Exact module split inside the package, names of internal helpers, histogram buckets, the auto-block threshold within 10–50 per hour, the user-agent summariser (small regex table, no dependency), the Worker's file names, and whether `/internal/edge-config` is cached by `ETag` or a version number.
