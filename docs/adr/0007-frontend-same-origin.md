# 7. The website and the API share one address

**Decision.** The browser only ever talks to the website's own address. That address passes
`/api` on to FastAPI: the Vite dev server does it on a PC, and a small Cloudflare Worker when hosted.
Photos are the exception: they hold no secrets and come straight from where they are stored. The access token is kept in memory only; the refresh token stays in its `HttpOnly`
cookie (see [ADR 3](0003-tokens.md)).

**Why.** With two addresses the refresh cookie would be a third-party cookie, which Safari blocks,
so iPhone users would be signed out on every reload. One address also means `CORS_ORIGINS` can
stay empty. Keeping the access token out of `localStorage` means a malicious script can't read it.

**Consequences.** A reload asks `/auth/refresh` for a new token. The API rotates the cookie on each
use and treats an old one as stolen after a few seconds, so the website sends one refresh at a
time: callers in a tab share one request and tabs queue behind a Web Lock. Tabs tell each other
about logins and logouts over a `BroadcastChannel`. Hiding pages per role is only a convenience;
the API remains the real guard.

Behind the Worker every visitor would seem to come from Cloudflare. The Worker therefore sends the
visitor's address with a shared secret, and the API believes the address only with that secret.
