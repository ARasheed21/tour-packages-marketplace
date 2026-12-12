# 3. Short access tokens and rotating refresh cookies

**Decision.** Access tokens are JWTs that last 15 minutes and are sent as a bearer header. The
refresh token is a random value in an `HttpOnly` cookie, stored hashed, and replaced on each use.

**Why.** Scripts in the browser can never read the refresh token. A stolen one is noticed, because
the old value comes back, and then the whole session ends.

**Consequences.** Every request still loads the account, so a suspension works at once. An old refresh
token is accepted for a few seconds after its replacement, for browsers with several tabs.
