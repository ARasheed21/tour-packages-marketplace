# 10. An API gateway in two layers: a package inside the app and the website's edge

**Decision.** Everything a request passes before and around its route lives in one package,
`backend/app/gateway/`, that imports nothing from the marketplace: request id, trace id and access
log, the visitor's address (with a ring of edge secrets), the origin lock, the block list, security
headers and CORS, request shape limits, load shedding, deadlines, declarative rate limits, generic
`Idempotency-Key` replay, a resilient client for outside services, and API versions. The app plugs in
through small ports (`app/integrations/gateway.py`) and calls `install_gateway(app, config, ports)`
once. The Cloudflare Worker that already serves the website is a cheap filter in front
(allowlist, header hygiene, block list, coarse limits, short caching, Turnstile). The API stays the real
guard: anything the edge checks, the API checks again.

**Why.** A standalone gateway (Kong, Tyk, KrakenD, Envoy) is another server, and there is no free host
for it without a card; it would also not know users, roles or suspensions, so the app would check
everything again. An edge-only gateway has 10 ms of CPU and no database. The pieces existed already
but were spread over `app/core/*`, each written for one need, so another project could not reuse them.

**Consequences.** One front door with a fixed, tested order (`ORDER` in `install.py`,
`unit/gateway/test_install.py`). `tests/contract/test_boundaries.py` fails if the package imports the
app. The audit and media modules may use the gateway, as they used `app.core` before. Limits and
breakers are in memory while there is one Railway instance; when there are more, `RATE_LIMIT_STORE=postgres`
moves the counts that must not double to an unlogged table ([ADR 21](0021-two-copies.md)). The origin lock starts in `report` mode and is
enforced once the edge is live. Bookings and media keep their own idempotency keys (they already replay, and their
contracts differ: concurrent double clicks all succeed, media keys expire after an hour); the generic
replay serves the routes that had none (reviews, problem reports, announcements). Phases: G1 the
package (no visible change), G2 identity (sessions, Google, API keys), G3 the edge
([spec](../superpowers/specs/2026-12-21-api-gateway-design.md)).

**The edge (G3).** `frontend/worker/edge/` has one small file per step; `config.ts` holds everything
that is about this project. Choices made while building it: the block list is refreshed behind a
request that goes to the API anyway, so it never delays a visitor or wakes the sleeping server. Public answers are kept in
Cloudflare's cache and in the isolate's memory, because Cloudflare does not say that the first works
on `workers.dev`. They carry no `stale-while-revalidate`: the Cache API ignores it and browsers would
show people old versions of their own changes. Since December 2026 the edge does that part itself: for a day
after the 60 seconds, visitors who are not signed in get the last answer at once while a new one is
fetched. Without it, the first visitor after a quiet hour waited up to 17 seconds for the server. The edge allows 60 sign-in calls a minute, not 30,
because the API's own limits (30 refreshes and 30 sign-ins) should be the ones people meet. The API's
"busy" is passed on, never retried.
