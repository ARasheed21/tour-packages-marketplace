# 3. Short access tokens and rotating refresh cookies

**Decision.** Access tokens are JWTs that last 15 minutes and are sent as a bearer header. The
refresh token is a random value in an `HttpOnly` cookie, stored hashed, and replaced on each use.

**Why.** Scripts in the browser can never read the refresh token. A stolen one is noticed, because
the old value comes back, and then the whole session ends.

**Consequences.** Every request still loads the account, so a suspension works at once. Access
tokens also carry the account's `token_version`. A new password or a suspension raises it, which ends
all of them. An old refresh
token is accepted for a few seconds after its replacement, for browsers with several tabs.

## Update (API gateway G2, 2026-12-21)

**Key ring.** Access tokens are signed by a ring of keys (`JWT_KEYS`, a JSON list of `{kid, secret}`;
the first signs, all verify). Each token names its key (`kid`), the issuer (`tpm-api`) and the
audience (`tpm-web`), with 30 seconds of leeway. Without `JWT_KEYS` the ring is one key made from
`JWT_SECRET`. Tokens from before the ring (no `kid`) are accepted until the server has been up for
one token lifetime, so nobody is signed out by the deploy.

**Sessions.** Each refresh-token family now has a row in `auth_sessions` (same id), named in the
access token as `sid`. It records how it began (`password` or `google`), a short device summary and
the network prefix (/24 or /48), and ends 90 days after sign-in however active it is
(`SESSION_ABSOLUTE_DAYS`). Ending a session revokes its refresh tokens and makes its access tokens
fail with `401 SESSION_ENDED` at once. People can list and end their own sessions; admins can end
all of someone's. Migration 0019 made a session for every family that was still alive.

**Other callers.** Scripts use API keys (`tpm_live_<prefix>_<secret>`, stored as a SHA-256 hash, with
scopes), never tokens. Both become one `Principal` in the gateway package.
