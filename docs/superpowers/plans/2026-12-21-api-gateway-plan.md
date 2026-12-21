# API Gateway Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the request handling spread over `app/core/*`, `core/deps.py`, `modules/auth` and the Cloudflare Worker into a robust, reusable API gateway in two layers: a gateway package inside FastAPI (G1), identity with sessions, Google sign-in and API keys (G2), and an edge layer in the existing Worker (G3). The website keeps working unchanged between phases.

**Architecture:** `backend/app/gateway/` owns the pipeline (context, client address, origin lock, block list, headers, CORS, request shape, load shedding, deadlines, rate-limit policies, idempotency, versions, outbound resilience, identity). It imports nothing from `app.*`; the marketplace plugs in through ports implemented in `app/integrations/gateway.py`. The Worker (`frontend/worker/edge/`) filters before Railway: allowlist, header hygiene, edge-born request id, block list, size, Cloudflare rate-limit bindings, timeout + safe retry, short cache of public GETs, Turnstile.

**Tech stack:** As before. **No new backend dependency** (`limits`, `pyjwt` (with the `crypto` extra declared, `cryptography` is already in the lock), `httpx`, `structlog`, `prometheus_client`). **No new frontend dependency** (GIS and Turnstile load as scripts; Worker uses the platform's `ratelimits` binding, Wrangler ≥ 4.36).

**Spec:** `docs/superpowers/specs/2026-12-21-api-gateway-design.md` (cited as GW§n). Copy both files from `/mnt/project-files/api-gateway/` into `docs/superpowers/{specs,plans}/` in the G1 PR.

## Global Constraints

- All earlier Global Constraints still apply (layers, error envelope, `RequestModel`, keyset pagination, UTC storage, lock order, no personal data in logs or metrics labels, audit in the same transaction, additive event contract).
- `app/gateway/**` imports only stdlib, `starlette`, `fastapi`, `pydantic`, `limits`, `jwt`, `httpx`, `structlog`, `prometheus_client`, `sqlalchemy` (stores only) and itself. Enforced by `tests/contract/test_boundaries.py` from Task G1.1. Nothing in `app.gateway` knows `User`, roles' meaning, or bookings.
- **G1 changes no visible behaviour** for the website: same limits (same numbers), same error codes and bodies, same headers plus new ones. The whole existing suite must pass with only import changes. Any test that needs a different assertion is a review flag.
- Fail-open only where GW§12 says so (limiter store, Turnstile outage, edge block-list fetch), each with a metric and a log line at `warning`. Everything else fails closed.
- Every route change: `scripts/access_matrix.py`, `docs/openapi.json` (`scripts/export_openapi.py`), `docs/authorization-matrix.md` and `docs/error-catalog.md` (`scripts/export_docs.py`), `frontend/src/api/schema.d.ts` regenerated.
- Migrations that backfill (0019 sessions) run on a **copy of production data** locally (port 5433) before merge, and print counts.
- New settings have safe defaults; the API starts with today's Railway variables unchanged. New variables are listed in `docs/runbooks/deploy.md` with when to set them.
- One PR per phase (`feat/gateway-g1-package`, `feat/gateway-g2-identity`, `feat/gateway-g3-edge`), CI green, Claude merges after Ahmed's go on a card, then **stop for Ahmed to test**. A new thread per phase.
- Work runs in the cloud container (apt Postgres on 5433; the Claude GitHub App is installed, so the thread pushes and opens the PR itself), or on Ahmed's PC through Remote Control (`C:\Ahmed\Projects\Tour Packages Marketplace`, Postgres 17 on 5433). C: is nearly full: no new caches.

## Review Focus

1. **Middleware order** (Task G1.10): request id outermost; client address before origin lock, block list and audit context; body limit before anything reads the body; load shedder before deadline. A test asserts the order.
2. **Deadline cancellation** (Task G1.6): a cancelled handler rolls back its session and never leaves a row lock; `statement_timeout` set per checkout, reset on return.
3. **Idempotency races** (Task G1.8): two concurrent requests with one key → one runs, one gets 409; a 5xx drops the record; replays are per principal.
4. **Identity cut-over** (Tasks G2.2–G2.4): old tokens (no `kid`, `iss`, `aud`, `sid`) keep working for their last 15 minutes after deploy; session backfill covers every active refresh family; ending a session stops its access token at the next request.
5. **Google linking** (Task G2.5): no path links a Google identity to an existing account without that account's password session.
6. **Edge trust** (Task G3.1, G3.7): spoofed headers dropped; enforcing the origin lock does not cut off the tick, `/health`, `/ready`, `/metrics` or docs.

---

## File Structure

```text
backend/app/gateway/                          NEW  the package (GW§5)
    __init__.py        public names: install_gateway, GatewayConfig, rate_limit, RatePolicy, Key,
                       idempotent, authenticate, require, Principal, ResilientClient, deprecated
    config.py, install.py, ports.py, errors.py
    context.py         (from core/request_id.py + core/metrics.py HTTP part)
    client.py          (from core/middleware.py ClientIpMiddleware) + secret ring, trusted host
    protect.py         origin lock, block list, headers (from core/middleware.py), request shape (body limit moved), shedder, deadline
    ratelimit.py       (from core/rate_limit.py) policies, keys, stores, headers
    idempotency.py     dependency + SqlIdempotencyStore
    outbound.py        ResilientClient, CircuitBreaker, RetryPolicy
    versions.py
    identity/          (G2) principal.py, tokens.py (key ring), authenticate.py, guards.py,
                       api_keys.py, google.py, sessions.py (helpers: UA summary, ip prefix)
backend/app/core/{request_id,middleware,rate_limit}.py   CHANGED  thin re-exports during G1, removed at end of G1
backend/app/core/security.py                  CHANGED  G2: token creation delegates to gateway.identity.tokens
backend/app/core/deps.py                      CHANGED  G2: CurrentUser etc. adapt Principal
backend/app/core/db.py                        CHANGED  statement_timeout per checkout, pool timeout → SERVER_BUSY
backend/app/core/email.py                     CHANGED  senders use ResilientClient
backend/app/rate_policies.py                  NEW  the 16 named limits as RatePolicy (same numbers) + defaults
backend/app/integrations/gateway.py           NEW  PrincipalLoader, BlockListSource, AuditSink, HumanCheck (G3)
backend/app/modules/gateway_admin/            NEW  block list admin (G1), API keys admin (G2)
backend/app/modules/auth/                     CHANGED  G2: sessions, google, identities routes; models AuthSession, UserIdentity
backend/app/modules/jobs/router.py            CHANGED  idempotency_cleanup job; G2 accepts jobs:run key
backend/app/modules/health/router.py          CHANGED  metrics via gateway; G2 accepts metrics:read key; G3 /internal/edge-config
backend/app/main.py                           CHANGED  install_gateway(...) replaces the middleware block
backend/migrations/versions/0018_gateway.py   NEW (G1)
backend/migrations/versions/0019_identity.py  NEW (G2)
backend/scripts/access_matrix.py              CHANGED  route check: auth decision + limit class
backend/scripts/load_smoke.py                 NEW (G1)
backend/tests/unit/gateway/test_*.py          NEW  each component on a bare Starlette app
backend/tests/integration/test_gateway_*.py, test_sessions.py, test_google_login.py, test_api_keys.py  NEW
backend/tests/security/test_edge_trust.py, test_tokens_keyring.py, test_google_tokens.py  NEW
docs/gateway/README.md, docs/gateway/schema.sql  NEW  reuse kit
docs/adr/0010-api-gateway.md                  NEW
docs/threat-model.md, docs/runbooks/deploy.md, docs/adr/0003-tokens.md  CHANGED
frontend/worker/index.ts                      CHANGED  G3: composes edge steps
frontend/worker/edge/{allow,headers,blocks,size,limits,fetch,cache,log,errors}.ts + *.test.ts  NEW (G3)
frontend/wrangler.jsonc                       CHANGED  G3: ratelimits, run_worker_first /docs /openapi.json
frontend/public/_headers                      CHANGED  G2: Google GIS origins; G3: Turnstile origins
frontend/src/features/auth/google/*           NEW (G2)
frontend/src/features/account/{sessions,signin-methods}/*  NEW (G2)
frontend/src/features/admin/{api-keys,blocks}/*  NEW (G2, G3)
frontend/src/features/auth/humanCheck.ts      NEW (G3)
frontend/src/api/errors.ts                    CHANGED  messages for new codes
.github/workflows/jobs.yml                    CHANGED  G3: API key instead of JOBS_TOKEN
```

---

## Phase G1: gateway package (PR `feat/gateway-g1-package`)

### Task G1.1: package skeleton and boundary

**Files:** `app/gateway/{__init__,config,ports,errors,install}.py`, `tests/contract/test_boundaries.py`, `tests/unit/gateway/test_install.py`.
- [ ] `GatewayConfig` frozen dataclass with every GW§11 setting and defaults; `Settings` → `GatewayConfig` builder in `app/integrations/gateway.py`.
- [ ] `ports.py` protocols per GW§5 (`PrincipalLoader` and `ApiKeyStore` stubs only until G2).
- [ ] `errors.py`: `GatewayError(code, message, status, headers)` and the envelope writer (same JSON shape as `core/errors.py::error_response`); `core/errors.py` reuses it so there is one envelope.
- [ ] Boundary test: allowed imports per Global Constraints; fails on any `app.` import inside `app/gateway`.
- [ ] `install_gateway(app, config, ports)` that, for now, installs nothing; a bare Starlette test app imports and installs it.
- [ ] Commit: `feat(gateway): package skeleton and boundary`.

### Task G1.2: request context and metrics move

**Files:** `gateway/context.py`, `core/request_id.py` (re-export), `core/metrics.py`, tests.
- [ ] Move `RequestIdMiddleware` → `RequestContext`; add `traceparent` (accept valid, else generate), `bytes_in/out`, `edge`, `principal_kind`, `rate_limited`, `shed`, `timed_out`, `idempotent_replay`, `version` fields (read from `scope["state"]`), `Server-Timing`.
- [ ] Metrics: `http_in_flight`, `gateway_rejections_total{reason}`, `idempotency_replays_total`, `outbound_requests_total{service,outcome}`, `circuit_state{service}`. Marketplace counters (deliveries, outbox, media) stay in `core/metrics.py`, which registers on the same registry.
- [ ] Existing tests for request ids, 500 envelope and access log pass unchanged.
- [ ] Commit: `feat(gateway): request context`.

### Task G1.3: client address, secret ring, trusted host

**Files:** `gateway/client.py`, `core/middleware.py` (re-export), `tests/unit/gateway/test_client.py`, `tests/security/test_edge_trust.py`.
- [ ] Move `ClientIpMiddleware`; secret ring from `EDGE_SECRETS` (comma list) with `PROXY_SECRET` as alias; constant-time compare against each; sets `scope["state"]["edge"]`.
- [ ] `TrustedHostMiddleware` with `ALLOWED_HOSTS` (default: any when not hosted; Railway host + `SITE_URL` host when hosted). Health checks from Railway use the internal host: include it.
- [ ] Tests: old secret and new secret both accepted; spoofed address without secret ignored; two `X-Visitor-IP` values ignored (existing).
- [ ] Commit: `feat(gateway): client address with secret ring`.

### Task G1.4: origin lock and block list (API side)

**Files:** `gateway/protect.py`, `modules/gateway_admin/{models,router,service,schemas}.py`, migration part, tests.
- [ ] `OriginLock` modes `off|report|enforce` with the exempt list in GW§6.3; `report` logs + counts; `enforce` → `403 EDGE_REQUIRED` (API-key acceptance hooks in G2).
- [ ] `gateway_blocks` model; `BlockList` middleware with 60 s in-memory cache from `BlockListSource`; CIDR match with `ipaddress`; `403 BLOCKED`.
- [ ] Admin routes `GET/POST/DELETE /api/v1/admin/blocks` (admin only, audited `gateway.block_added/removed`, max 1000 entries, refuses blocking `0.0.0.0/0`, `::/0` or the caller's own address).
- [ ] Auto-block: count auth-route 429s per address in memory; over the threshold in an hour → 1-hour block row, audited (actor `system`).
- [ ] Commit: `feat(gateway): origin lock and block list`.

### Task G1.5: headers, CORS, request shape

**Files:** `gateway/protect.py`, tests.
- [ ] Move `SecurityHeadersMiddleware`; add API CSP, `Cross-Origin-Resource-Policy`, default `Cache-Control: no-store` unless the response set one.
- [ ] CORS installed by the gateway with today's options.
- [ ] `RequestShape`: moved body limit (per-route table from config, media content path kept), `415 UNSUPPORTED_MEDIA_TYPE` for non-JSON bodies on routes not declaring other types (the declaring is a route `openapi_extra`/marker read at start-up), URL, query count, header size limits, method allowlist.
- [ ] Commit: `feat(gateway): security headers and request shape`.

### Task G1.6: load shedder, deadlines, database timeouts

**Files:** `gateway/protect.py`, `core/db.py`, tests (`tests/integration/test_gateway_deadline.py`).
- [ ] `LoadShedder(max_in_flight)`: counter, `503 SERVER_BUSY` + `Retry-After: 2`, exempt `/health`, `/ready`, `/metrics`.
- [ ] `Deadline`: `asyncio.timeout(budget)` around the app; per-route budget via a `budget(seconds)` route marker; on timeout and before the response started → `504 TIMEOUT`; after start → close the connection and log.
- [ ] `core/db.py`: on checkout `SET statement_timeout = <budget-1s>` (tick and worker sessions get their own value), reset on return; `TimeoutError` from the pool → `SERVER_BUSY`.
- [ ] Tests: slow handler → 504 and its transaction rolled back (row unlocked: a second request can lock it); 65 concurrent slow requests with limit 64 → one 503; health still answers.
- [ ] Commit: `feat(gateway): load shedding and deadlines`.

### Task G1.7: rate-limit policies

**Files:** `gateway/ratelimit.py`, `app/rate_policies.py`, every router using `limit_per_ip`/`limiter.hit`, `core/rate_limit.py` (re-export), tests.
- [ ] `RatePolicy(name, limits, key, algorithm)`, `Key.ip | principal | ip_and(field) | field(name) | global_`; `rate_limit(*policies)` dependency; `hit()` for in-handler checks (login's email keys, forgot-password silent limit).
- [ ] Stores: `MemoryStore` (wraps `limits` storage), `PostgresStore` (`rate_limit_counters` UNLOGGED, upsert per window). Store errors → allow + metric + warning.
- [ ] Defaults per GW§6.7 applied by a router-level dependency on `/api/*`; existing named limits become policies with the **same numbers**; `RateLimit-Policy`/`RateLimit` headers.
- [ ] Tests: existing `tests/security/test_limits.py` unchanged and green; store parity tests (memory vs postgres) for the same sequence; IPv6 /64 grouping kept.
- [ ] Commit: `feat(gateway): declarative rate limits`.

### Task G1.8: generic idempotency

**Files:** `gateway/idempotency.py`, booking/media/review/report/announcement routers, migration part, `modules/jobs/router.py`, tests.
- [ ] `idempotent(scope, ttl, required=False)` dependency + response capture (wraps the route's response; JSON bodies only, ≤ 256 KB stored).
- [ ] `SqlIdempotencyStore`: begin (`INSERT … ON CONFLICT DO NOTHING` + read, own transaction), finish, drop on 5xx, `locked_until` = request budget.
- [ ] Apply to the routes of Q12; keep the domain keys in bookings/media as they are.
- [ ] Job `idempotency_cleanup` (≤ 5000 rows per tick).
- [ ] Tests: replay identical (status, body, `Idempotent-Replayed`), mismatch 422, concurrent 409, 5xx then retry runs, another user's same key is independent.
- [ ] Commit: `feat(gateway): idempotency keys with replay`.

### Task G1.9: outbound resilience, versions, route check

**Files:** `gateway/outbound.py`, `core/email.py`, `gateway/versions.py`, `scripts/access_matrix.py`, tests.
- [ ] `ResilientClient(service, timeouts, retry, breaker, max_concurrency)`; `CircuitBreaker` with an injectable clock; retries only when `safe=True`; respect caller deadline (`gateway` exposes the remaining budget via a contextvar).
- [ ] Email senders use it (Mailjet `safe=False`, Gmail script `safe=False`); breaker open → `EmailSender` skips to the next provider (existing fallback).
- [ ] `versions.py`: `ApiVersion`, `deprecated(sunset, link)` route marker → headers; JSON 404 for unknown `/api/*`.
- [ ] Start-up check (and CI via `access_matrix.py`): every `/api/*` route is public-marked or has an auth dependency, and has a rate-limit class.
- [ ] Commit: `feat(gateway): resilient outbound calls and API versions`.

### Task G1.10: install, migration 0018, docs, deploy

**Files:** `gateway/install.py`, `main.py`, `migrations/versions/0018_gateway.py`, `scripts/load_smoke.py`, docs.
- [ ] `install_gateway` adds middleware in GW§5 order; `main.py` middleware block replaced by one call; test asserts the order. Remove the `core/*` re-exports and update imports.
- [ ] Migration 0018: `idempotency_records`, `gateway_blocks`, `rate_limit_counters` (UNLOGGED); down drops them.
- [ ] `load_smoke.py`: 200 concurrent mixed requests to local; record p95, 503 count, zero 500s in the PR.
- [ ] Docs: ADR 0010, `docs/gateway/README.md` (reuse checklist) + `schema.sql`, threat model sections (edge bypass, load shedding, idempotency), deploy runbook (`ORIGIN_LOCK=report`, `EDGE_SECRETS`), error catalog regen; website `api/errors.ts` messages for new codes.
- [ ] Full suite, ruff, mypy, frontend tests, E2E. Commit, push, PR, merge after Ahmed's go. **Stop for Ahmed to test**: website works as before; `/metrics` shows new series; a direct call to the Railway `/api/v1/tours` is logged as `origin` in report mode.

**G1 definition of done:** all existing tests green with import-only changes; new gateway unit tests run on a bare Starlette app; live site unchanged; Railway logs show the new access-log fields.

---

## Phase G2: identity (PR `feat/gateway-g2-identity`)

### Task G2.1: Google setup spike (with Ahmed, no app code)

- [ ] Ahmed creates a Google Cloud project (no billing), consent screen External with `openid email profile`, Web client with JavaScript origins `https://tour-packages.ara4eed21.workers.dev` and `http://localhost:5173`.
- [ ] Confirm: the `workers.dev` origin is accepted; the app can be set "In production" without verification for these scopes. **If not:** ship G2 without the Google routes enabled (`GOOGLE_CLIENT_ID` empty → 404) and note it on the roadmap until a custom domain exists.
- [ ] Record the client id (public) in the PR; nothing secret is needed for the ID-token flow.

### Task G2.2: principal, key ring, authenticate

**Files:** `gateway/identity/{principal,tokens,authenticate,guards}.py`, `core/security.py`, `core/deps.py`, `integrations/gateway.py`, tests.
- [ ] `KeyRing` from `JWT_KEYS` (JSON) or `JWT_SECRET` (`kid="k0"`); sign with current, verify with any accepting; `iss`, `aud`, `sid`, 30 s leeway; tokens without `kid`/`iss`/`aud`/`sid` accepted for one TTL after deploy (`LEGACY_TOKENS_UNTIL` computed at start + 15 min), then refused.
- [ ] `authenticate` → `Principal`; `PrincipalLoader` in integrations loads `UserFacts` + session state in one query. `CurrentUser`, `AdminUser`, `TravelerUser`, `ProviderUser`, `ApprovedProvider` keep their names as adapters.
- [ ] Tests: rotation (old key accepting, new current), `alg` confusion, wrong `aud`/`iss`, expired, legacy window.
- [ ] Commit: `feat(identity): principal and token key ring`.

### Task G2.3: sessions table and backfill (migration 0019 part 1)

**Files:** `modules/auth/models.py`, `modules/auth/service.py`, `migrations/versions/0019_identity.py`, tests.
- [ ] `auth_sessions` per GW§7.3; created on login/Google; `last_used_at` on refresh; absolute expiry checked on refresh; `ip_prefix` and `user_agent_summary` set at creation.
- [ ] Backfill from refresh families with an unrevoked, unexpired token. Test on a copy of production data; print counts.
- [ ] Retention job extended: clear `ip_prefix`/`user_agent_summary` after 90 days.
- [ ] Commit: `feat(identity): sessions`.

### Task G2.4: sessions API and website

- [ ] `GET /auth/sessions`, `DELETE /auth/sessions/{id}`, `POST /auth/sessions/end-others`; admin `POST /admin/users/{id}/end-sessions`. Audited. Ending the current one clears the cookie.
- [ ] Website: Account → "Where you're signed in" (list, end, end others).
- [ ] Commit: `feat(identity): manage sessions`.

### Task G2.5: Google sign-in and linking

**Files:** `gateway/identity/google.py`, `modules/auth/{router,service,models}.py`, migration part, `frontend/src/features/auth/google/*`, `public/_headers`, tests.
- [ ] `GoogleVerifier(client_id, jwks_client)`: JWKS fetched with `ResilientClient(service="google.jwks")`, cached by `Cache-Control`, one forced refresh on unknown `kid`; checks per GW§7.4.
- [ ] `user_identities`; `users.password_hash` nullable; `users.email_verified_at`.
- [ ] `GET /auth/google/nonce` (sets `HttpOnly` nonce cookie, returns the nonce), `POST /auth/google`, `GET/POST/DELETE /auth/identities[/google]`. Paths per GW§7.4 incl. `409 ACCOUNT_EXISTS_LINK_REQUIRED`, `409 LAST_SIGN_IN_METHOD`. Rate-limited like login. Audited.
- [ ] Login with password for an account without one → same `INVALID_CREDENTIALS` (no hint). Forgot-password works for Google-only accounts (sets a first password).
- [ ] Website: GIS button on Login and Register (lazy-loaded script), "Continue with Google" handling of 409 with a clear message, Account → sign-in methods (link/unlink). CSP updated.
- [ ] Tests with our own RSA key + fake JWKS: each claim failure, unknown `kid`, nonce mismatch, new user, existing identity, link-required, link while signed in, unlink last method refused, suspended user refused.
- [ ] Commit: `feat(identity): Google sign-in`.

### Task G2.6: API keys

**Files:** `gateway/identity/api_keys.py`, `modules/gateway_admin/*`, `modules/jobs/router.py`, `modules/health/router.py`, migration part, admin website page, tests.
- [ ] Key format and storage per GW§7.5; `ApiKey` scheme in `authenticate`; `require(scopes=…)`; per-key rate; `last_used_at` throttled.
- [ ] Admin routes + page "API keys" (create shows the key once with a copy button; list; revoke). Audited.
- [ ] `/internal/tick` accepts `JOBS_TOKEN` **or** a `jobs:run` key; `/metrics` accepts `METRICS_TOKEN` **or** `metrics:read`. Origin lock `enforce` accepts API keys.
- [ ] Tests: wrong prefix, wrong secret (constant-time path), revoked, expired, scope missing → `403 INSUFFICIENT_SCOPE`, key never appears in logs.
- [ ] Commit: `feat(identity): API keys`.

### Task G2.7: docs, deploy, stop

- [ ] ADR 0003 updated (key ring, `sid`, sessions); threat model (Google linking, key leakage); deploy runbook (`GOOGLE_CLIENT_ID`, `VITE_GOOGLE_CLIENT_ID`, optional `JWT_KEYS`); generated docs.
- [ ] Full suite + E2E (stubbed GIS). PR, merge after go. **Stop for Ahmed to test**: Google sign-in live, sessions page, create an API key and call `/metrics` with it.

**G2 definition of done:** nobody was signed out by the deploy; Google sign-in works live (or is cleanly off per G2.1); sessions can be ended; keys work on tick and metrics.

---

## Phase G3: edge layer (PR `feat/gateway-g3-edge`)

### Task G3.1: Worker structure, hygiene, request id, errors

**Files:** `frontend/worker/index.ts`, `frontend/worker/edge/{allow,headers,errors,log}.ts` + tests.
- [ ] Compose steps as small functions `(ctx) => Response | undefined`; one JSON log line per API request.
- [ ] Allowlist and methods (GW§8.1), header hygiene and edge-born `X-Request-ID` (GW§8.2), errors in the API's envelope with the request id.
- [ ] Rename `PROXY_SECRET` → `EDGE_SECRET` in the Worker, reading the old name as fallback.
- [ ] Commit: `feat(edge): worker steps and header hygiene`.

### Task G3.2: block list and edge config

- [ ] API: `GET /internal/edge-config` (edge secret or `edge:config` key) → `{version, blocks}`, `ETag`.
- [ ] Worker: isolate cache + Cache API 60 s, fail open with the last copy; CIDR match (IPv4/IPv6) in plain TS; `403 BLOCKED`.
- [ ] Admin website page "Blocked addresses" (list, add with reason and expiry, remove).
- [ ] Commit: `feat(edge): block list`.

### Task G3.3: size, rate-limit bindings, timeout and retry

- [ ] `wrangler.jsonc` `ratelimits`: `EDGE_GENERAL` (600/60 s), `EDGE_AUTH` (30/60 s); key = visitor address (IPv6 /64).
- [ ] `Content-Length` > 1 MB → 413.
- [ ] `fetch` with 30 s `AbortSignal.timeout`; GET/HEAD single retry after 500 ms on network error/502/503; 502/504 envelopes.
- [ ] Tests with mocked bindings and fetch: retry only for GET, never for POST; limit → 429 with `Retry-After`.
- [ ] Commit: `feat(edge): limits, timeouts and retry`.

### Task G3.4: public GET cache

- [ ] API: catalog public routes set `Cache-Control: public, s-maxage=60, stale-while-revalidate=300` (gateway marker `cache_public(60)`); everything else stays `no-store`.
- [ ] Worker: Cache API only for GET without `Authorization` and with that header from the API; `X-Edge-Cache: HIT|MISS` header.
- [ ] Tests: authenticated GET never cached; POST never cached; cache key includes query.
- [ ] Commit: `feat(edge): cache public catalog reads`.

### Task G3.5: Turnstile

- [ ] Ahmed creates a Turnstile widget (free, no card) for the website host and `localhost`; site key to the website build, secret to Railway.
- [ ] API: `HumanCheck` via `ResilientClient(service="turnstile")`; `human_check()` dependency on register and forgot-password, and on login when the client says it showed the widget or after 3 failed logins for that address (server-side counter); fail open when the breaker is open.
- [ ] Website: `humanCheck.ts` (lazy-loaded invisible widget), header `X-Human-Check`; CSP for `challenges.cloudflare.com`.
- [ ] Tests with Turnstile's documented test keys (always pass / always fail).
- [ ] Commit: `feat(edge): Turnstile on sign-up and recovery`.

### Task G3.6: docs through the site, tick on an API key

- [ ] `run_worker_first` adds `/docs`, `/openapi.json`; Swagger "Try it out" works from the website address.
- [ ] Ahmed creates a `jobs:run` key in Admin → API keys and saves it as the GitHub secret `JOBS_API_KEY`; `jobs.yml` uses it. `JOBS_TOKEN` stays one more phase as fallback.
- [ ] Commit: `chore(edge): docs via site, tick with API key`.

### Task G3.7: enforce the origin lock, docs, stop

- [ ] After deploy and a check that the site, tick, `/ready`, `/metrics` and docs work: set `ORIGIN_LOCK=enforce` in Railway (a variable change, reversible in one minute; written in the rollback runbook).
- [ ] Threat model (edge layer), `docs/runbooks/website.md` (bindings, edge config, Turnstile keys, the 100k/day ceiling and what error 1027 looks like), status report and roadmap docs updated in place.
- [ ] PR, merge after go. **Stop for Ahmed to test**: register with Turnstile, a blocked test address gets 403, `X-Edge-Cache: HIT` on a second tours list load, direct Railway `/api/v1/tours` → 403 `EDGE_REQUIRED`.

**G3 definition of done:** every browser API call passes the edge; floods and blocked addresses stop at Cloudflare; the API refuses direct calls except the exempt list and API keys; the tick runs on a key.

---

## After G3

The API gateway is complete. Follow-ups that fit the model without rework: email verification (then Q3 can auto-link), MFA/passkeys on sessions, partner API keys with quotas, EdDSA tokens for a second service, Cloudflare WAF rules when a custom domain exists, Postgres rate-limit store when Railway runs two instances.
