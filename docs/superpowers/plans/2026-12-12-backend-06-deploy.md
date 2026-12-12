# Backend Plan 6: final audit and deployment

> **For agentic workers:** executed natively in one session, with one fresh reviewer at the end. Steps use checkbox syntax.

**Goal:** close the gaps found in the final audit, then run the API on Render with Neon.

**Architecture:** hosting differences live in settings and in small classes behind the existing `Storage` and `EmailSender` protocols. No business module knows where it runs.

**Tech stack:** as before, plus boto3 (S3), httpx (email API). moto for tests.

**Spec:** `docs/superpowers/specs/2026-12-11-backend-mvp-design.md` §13, §14, §17, §19.

## What the audit found

All 58 operations of the MVP file exist, 663 tests pass, and `uv audit` finds no vulnerable package. Gaps:

| # | Gap | Task |
| --- | --- | --- |
| 1 | Neon's connection string (`postgresql://…?sslmode=require&channel_binding=require`) does not work with asyncpg | 1 |
| 2 | The placeholder `JWT_SECRET` from `.env.example` is long enough to be accepted when hosted; so are insecure cookies and a localhost database | 1 |
| 3 | No timeouts on database connections and statements | 1 |
| 4 | Images are lost whenever the free server restarts | 2 |
| 5 | Nobody receives password reset codes. Sending inside the request would also show by its timing which emails exist | 3 |
| 6 | After a password reset, older unused codes still work until they expire | 3 |
| 7 | Behind the proxy all visitors share one address, for the rate limits and in the audit log | 4 |
| 8 | Uvicorn's own access log prints query strings, so an admin's search for an email ends up in the logs | 4 |
| 9 | Render sets `WEB_CONCURRENCY`; more than one worker would multiply the in-memory rate limits | 4 |
| 10 | Argon2 runs on the event loop. On a small server one login stops all other requests meanwhile | 5 |
| 11 | No limit on open booking requests per traveler | 6 |
| 12 | Free Render has no shell, so `create_admin.py` cannot be run there | 4 |
| 13 | CI does not check dependencies for known vulnerabilities | 7 |
| 14 | No runbooks | 7 |

## Global constraints

- Frankfurt for both Render and Neon. One process.
- No secret in the repo. No `render.yaml`: Render asks for a credit card before it accepts one.
- New error codes go to `app/core/error_catalog.py`; regenerate `docs/` afterwards.

## Review focus

- A setting left empty in the Render dashboard must mean "not set".
- A visitor sends a forged `CF-Connecting-IP` or `X-Forwarded-For`.
- The email service is down or refuses: the answer stays 202 and the error is logged without the code or the address.
- The bucket is unreachable during an upload: an error, and no image row.
- Two requests at once from a traveler who is one below the limit.

## Tasks

- [x] **1. Settings and database.** `Settings.database_url` is normalised by `normalise_database_url(url: str) -> str` (asyncpg driver, `sslmode` becomes `ssl`, `channel_binding` is dropped). Empty variables are ignored. With `environment` staging or production, refuse a `change-me` secret, `refresh_cookie_secure=false` and a local database. `media_base_url` defaults to `RENDER_EXTERNAL_URL` + `/media`. Connect timeout 10 s, statement timeout 30 s. Tests: `tests/unit/test_config.py`.
- [x] **2. S3 storage.** `S3Storage` in `app/core/storage.py`, chosen when `S3_BUCKET` is set; then endpoint, key id and secret are required. Objects get a one-year immutable `Cache-Control`. Tests with moto: `tests/integration/test_s3_storage.py`.
- [x] **3. Email.** `BrevoEmailSender` (HTTPS, because free Render blocks SMTP), chosen when `BREVO_API_KEY` is set; then `EMAIL_FROM` is required. The code is sent after the response. A used code invalidates the person's other codes.
- [x] **4. Entry point and addresses.** `ClientIpMiddleware` uses the header named in `CLIENT_IP_HEADER` (Render: `cf-connecting-ip`, which Cloudflare always overwrites). Uvicorn runs with one worker and no access log. If `ADMIN_EMAIL` and `ADMIN_PASSWORD` are set, the container creates the admin.
- [x] **5. Argon2 off the event loop**, on one thread, so memory stays bounded.
- [x] **6. Open request limit.** Platform setting `max_open_requests_per_traveler`, default 10, 1 to 100. Over it: `409 TOO_MANY_OPEN_REQUESTS`. The traveler's row lock becomes exclusive so that simultaneous requests are counted correctly.
- [x] **7. Delivery.** `uv audit` in its own workflow, `docs/runbooks/{deploy,rollback,incidents}.md`, threat model and README updated.
- [x] **Review points.** Route names were lost behind the proxy; password checks held database connections; an old password could open a session during a reset; reset emails had no limit per address; the admin reset command lacked a setting; a new vulnerability would have blocked deploys.
- [x] **Change of host.** Render asks for a card even for a free service, so the API goes to Railway. The variables for it are in `docs/runbooks/deploy.md`.
- [x] **8. Deploy**, check the live API, and rehearse a rollback. Done on 2026-12-12: sign-up, login, the image bucket and the rate limits work live, forged address headers are ignored, and a rollback took under a minute without downtime.
