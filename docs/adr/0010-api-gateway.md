# 10. An API gateway in two layers: a package inside the app and the website's edge

**Decision.** Everything a request passes before and around its route lives in one package,
`backend/app/gateway/`, that imports nothing from the marketplace: request id, trace id and access
log, the visitor's address (with a ring of edge secrets), the origin lock, the block list, security
headers and CORS, request shape limits, load shedding, deadlines, declarative rate limits, generic
`Idempotency-Key` replay, a resilient client for outside services, and API versions. The app plugs in
through small ports (`app/integrations/gateway.py`) and calls `install_gateway(app, config, ports)`
once. In G3 the Cloudflare Worker that already serves the website adds a cheap filter in front
(allowlist, header hygiene, block list, coarse limits, short caching, Turnstile). The API stays the real
guard: anything the edge checks, the API checks again.

**Why.** A standalone gateway (Kong, Tyk, KrakenD, Envoy) is another server, and there is no free host
for it without a card; it would also not know users, roles or suspensions, so the app would check
everything again. An edge-only gateway has 10 ms of CPU and no database. The pieces existed already
but were spread over `app/core/*`, each written for one need, so another project could not reuse them.

**Consequences.** One front door with a fixed, tested order (`ORDER` in `install.py`,
`unit/gateway/test_install.py`). `tests/contract/test_boundaries.py` fails if the package imports the
app. The audit and media modules may use the gateway, as they used `app.core` before. Limits and
breakers are in memory while there is one Railway instance; `RATE_LIMIT_STORE=postgres` switches the
counters to an unlogged table when there are more. The origin lock starts in `report` mode and is
enforced in G3. Bookings and media keep their own idempotency keys (they already replay, and their
contracts differ: concurrent double clicks all succeed, media keys expire after an hour); the generic
replay serves the routes that had none (reviews, problem reports, announcements). Phases: G1 the
package (no visible change), G2 identity (sessions, Google, API keys), G3 the edge
([spec](../superpowers/specs/2026-12-21-api-gateway-design.md)).
