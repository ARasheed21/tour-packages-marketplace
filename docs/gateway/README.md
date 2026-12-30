# The API gateway package

`backend/app/gateway/` is the request pipeline of the API: everything a request passes before and
around its route. It imports nothing from the marketplace, so another FastAPI project can copy it
([ADR 10](../adr/0010-api-gateway.md), [spec](../superpowers/specs/2026-12-21-api-gateway-design.md)).

## What a request passes (outermost first)

| Step | Does | Answers when it refuses |
| --- | --- | --- |
| `RequestContext` | `X-Request-ID` (kept if valid, else `req_<uuid7>`), a trace of its own (OpenTelemetry), one access-log line, metrics, `Server-Timing`, the 500 envelope | `500 INTERNAL_ERROR` |
| `SecurityHeaders` | nosniff, `X-Frame-Options`, `Referrer-Policy`, CSP and CORP, HSTS when hosted, `Cache-Control: no-store` on the API | |
| `ClientAddress` | the visitor's address from the edge (with any secret of the ring) or the hosting proxy; marks `edge` | |
| `TrustedHostMiddleware` | only with `allowed_hosts` | `400` |
| `CORSMiddleware` | the configured origins | |
| `OriginLock` | API calls that skipped the edge: `report` logs and counts, `enforce` refuses | `403 EDGE_REQUIRED` |
| `BlockListGuard` | addresses and networks from your `BlockListSource`, read once a minute, fail open | `403 BLOCKED` |
| your steps | `after_client=[...]`, such as an audit context that needs the address | |
| `RequestShape` | methods, address length, query count, header size, body size, JSON bodies on the API | `405`, `414 URI_TOO_LONG`, `431 HEADERS_TOO_LARGE`, `413 PAYLOAD_TOO_LARGE`, `415 UNSUPPORTED_MEDIA_TYPE` |
| `LoadShedder` | at most `max_in_flight` requests inside, and `max_in_flight_per_client` from one address; health and metrics always answered | `503 SERVER_BUSY` + `Retry-After: 2` |
| `Deadline` | a budget per request (`budget(seconds)` changes it); the handler is cancelled and its session rolls back | `504 TIMEOUT` |
| `IdempotencyCapture` | keeps the answer of a request whose `Idempotency-Key` was begun | |

Then the route's dependencies: `rate_limit(...)` (and the default limits), `idempotent(...)`,
`deprecated(...)`, `budget(...)`, `cache_public(...)`, `human_check()`.

## Adopting it in another project

1. Copy `backend/app/gateway/`, and `frontend/worker/edge/` if a Cloudflare Worker serves your site
   (see [below](#the-edge)). Its dependencies: `fastapi`,
   `starlette`, `pydantic`, `limits`, `pyjwt`, `httpx`, `structlog`, `prometheus_client`,
   `sqlalchemy` (stores only) and `uuid6`.
2. Create the tables in [`schema.sql`](schema.sql) (only those you use).
3. Build a `GatewayConfig` from your settings, and the ports you need:
   - `principal_key(request) -> str | None`: who is calling, without a database read (for limits and
     idempotency). Ours reads the user id from a valid access token. An API key counts only once
     `check_api_key` accepted it; before that the caller is counted by address.
   - `BlockListSource`: `networks()` and `add_temporary(network, reason, until)`.
   - `HumanCheck`: `Turnstile(secret, ResilientClient("turnstile"), metrics)` is ready to use. None: off.
   - `IdempotencyStore`: `SqlIdempotencyStore(sessionmaker)` is ready to use.
4. Call it once, after your own exception handlers:

   ```python
   gateway = install_gateway(
       app,
       config,
       GatewayPorts(principal_key=..., block_source=..., idempotency=SqlIdempotencyStore(sessions)),
       metrics=metrics,          # a GatewayMetrics, or a subclass with your own series
       on_error=alerts,          # optional: async (scope, exception, request_id)
       raw_paths=[r"^/api/v1/files/[^/]+$"],   # API paths whose bodies are not JSON
   )
   # Several copies of the app: store=PostgresStore(sessions with connections of their own). It
   # counts the policies marked `shared`. Everything else is counted in each copy's memory.
   app.state.rate_limiter = RateLimiter(metrics=metrics)
   api = APIRouter(prefix="/api/v1", dependencies=[Depends(default_limits)])
   ```

5. On routes:

   ```python
   LOGIN = RatePolicy("login", "5/minute", key=Key.ip_and("email"), algorithm="moving", auto_block=True)

   @router.post("/login", dependencies=[rate_limit(LOGIN)])
   @router.post("/orders", dependencies=[idempotent("orders.create")])
   @router.post("/internal/tick", dependencies=[budget(55)])
   @router.get("/articles", dependencies=[cache_public(60)])   # the edge may keep it
   @router.post("/register", dependencies=[rate_limit(REGISTER), human_check()])
   @router.get("/old", dependencies=[deprecated(date(2027, 6, 30), "/docs/changes")])
   ```

6. Outside services: one `ResilientClient("service-name", timeout=..., metrics=metrics)` each; pass
   `safe=True` only for calls that do no harm when repeated.
7. Run its tests: `tests/unit/gateway/` work on a bare app; copy them with the package.

## The edge

`frontend/worker/edge/` is a filter in front of the API, for a Cloudflare Worker on the free plan. It
has no dependencies. Change `config.ts` (addresses, limits, timeouts), call `createEdge()` from the
Worker, and add the `ratelimits` bindings and `run_worker_first` of `wrangler.jsonc`. The API needs a
route that tells it the blocked networks (ours: `edge_config` in `modules/gateway_admin/router.py`)
and one of the edge secrets on both sides. What each step does:
[the website's runbook](../runbooks/website.md#what-the-worker-does).

## Errors it adds

`BLOCKED`, `EDGE_REQUIRED`, `HUMAN_CHECK_FAILED` (403), `IDEMPOTENCY_KEY_REQUIRED` (400), `IDEMPOTENCY_IN_PROGRESS` (409),
`IDEMPOTENCY_KEY_REUSED` (422), `URI_TOO_LONG` (414), `HEADERS_TOO_LARGE` (431), `TIMEOUT`,
`UPSTREAM_TIMEOUT` (504), `UPSTREAM_UNAVAILABLE` (502). `errors.GATEWAY_ERRORS` lists them for your
catalog.

## Metrics

`http_requests_total`, `http_request_duration_seconds`, `http_in_flight`,
`gateway_rejections_total{reason}`, `idempotency_replays_total`,
`outbound_requests_total{service,outcome}`, `circuit_state{service}`. Labels take known values only.
