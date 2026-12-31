# Deploying

This is the API. The website has [its own guide](website.md).

This page is about the live API, at https://tour-packages-marketplace-production.up.railway.app: the API on Railway (Docker), the database and the image bucket on Neon (Frankfurt). Both are free and need no credit card, which is why it is not Render, Koyeb or Northflank. The service is set up by hand with the values below.

## Every change

1. Open a pull request. `main` is protected: nobody, the owner included, can push to it or merge before the `backend`, `docker`, `frontend`, `rollback` and `breaking` checks pass on an up-to-date branch.
2. Merge it. It goes to the [staging site](staging.md), and to the live one with [the release button](release.md), which moves the branch `live`.
3. The container waits for the database, applies the migrations, and starts. Railway only switches over once `/health` answers.
4. Check it:
   ```bash
   curl https://<service>.up.railway.app/ready
   ```

Migrations must work with the version of the code that is still running: first add, and remove in a later release. Otherwise a rollback breaks.

A migration waits at most 2 seconds for a table that something is reading, such as the daily backup, so the site is not held up behind it. It tries again for two and a half minutes. After that the deploy fails, nothing has changed, and the version before keeps running: deploy again.

## The first setup

1. **Neon:** create a project in AWS Europe (Frankfurt), Postgres 17. In **Object storage**, create the bucket `tour-images` with access level `public_read`, and the bucket `media-private` with access level `private` (it cannot be changed later). On `media-private`, add a CORS rule: methods `POST` and `PUT`, origins the website (`SITE_URL`) and `http://localhost:5173`, headers `*`, max age `3600` (`cd backend && uv run python scripts/set_media_cors.py` sets it and checks it from outside). The website's `connect-src` and `img-src` in `frontend/public/_headers` must name the bucket's address (`S3_ENDPOINT_URL`). Uploads go there first, straight from the browser; see [the media service](../media/README.md).
2. **Neon → Connect:** copy the connection string with *connection pooling off*. On the **Storage** tab, copy the endpoint, key id and secret.
3. **Railway → New project → GitHub repository:** choose this repository, then in the service:
   - Settings → Source: root directory `/backend`, branch `live`, auto deploy on. This needs Railway's GitHub app to have access to the repository. **Wait for CI** off: the release button has already looked at it.
   - Settings → Deploy: health check path `/health`. Not `/ready`: a sleeping database must not fail a deploy. Serverless on. Draining 30 seconds, overlap 10 seconds: open requests are finished before the old version stops.
   - Settings → Scale: EU West, close to the database.
   - Settings → Networking: generate a domain for port `8000`, and set `PORT=8000` under Variables.
   - Variables: the settings in the next section. Choose the admin's email and password there.
4. Log in as the admin, then delete `ADMIN_PASSWORD` in Railway.
5. The trial ends after 30 days or $5. Then choose the **Free** plan on Railway's plans page, and redeploy.

To set a new admin password later, put it in `ADMIN_PASSWORD` in Railway, let it redeploy, and run this in the service's **Console** tab. It also signs that admin out everywhere. Then delete `ADMIN_PASSWORD` again.

```bash
PATH=/app/.venv/bin:$PATH python scripts/create_admin.py --reset-password
```

## Settings

| Variable | Hosted value |
| --- | --- |
| `ENVIRONMENT` | `production`, which it also is without the variable. `staging` is for [the staging site](staging.md) |
| `DATABASE_URL` | Secret. Neon's address as shown there. The API always checks the server's certificate and name, whatever `sslmode` says, so another Postgres needs a certificate from a public authority |
| `JWT_SECRET` | Secret, 32 characters or more: `openssl rand -hex 32`. Changing it ends every access token; people stay signed in through their refresh cookie |
| `GOOGLE_CLIENT_ID` | `861903529926-rsusvsf0s1jg8oatu7oamedb5c8e2f45.apps.googleusercontent.com` (public). Without it Google sign-in is off and the button is hidden. Google Cloud project "Tour Packages"; allowed origins are the website and `http://localhost:5173` |
| `TURNSTILE_SECRET` | Secret, from Cloudflare. Turns the bot check on. Only after the website has its site key: [how](website.md#turning-on-the-bot-check) |
| `JWT_KEYS` | Optional. A JSON list `[{"kid":"k2","secret":"…","status":"current"},{"kid":"k1","secret":"…","status":"accepting"}]`, each secret 32 characters or more. Exactly one is `current` and signs; `accepting` ones are only believed. To change the key without a break: add the new one as `accepting`, deploy, swap the two statuses, deploy, remove the old one 15 minutes later. Once it is set, `JWT_SECRET` is not used for access tokens any more; to keep its tokens during the first change, list its value with the kid `k0`. Without `JWT_KEYS`, `JWT_SECRET` is the only key |
| `JWT_ISSUER`, `JWT_AUDIENCE`, `SESSION_ABSOLUTE_DAYS` | Optional, defaults `tpm-api`, `tpm-web`, `90` |
| `METRICS_TOKEN` | Secret, made the same way. Send it as a bearer token to read `/metrics`. Or create an API key with `metrics:read` (admin → API keys) and send it as `X-API-Key` |
| `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_EXPORTER_OTLP_HEADERS` | Optional, both or neither. Secret, from Grafana Cloud. Where traces, warnings and errors go: [monitoring](monitoring.md#setting-it-up). Without them nothing is sent |
| `CLIENT_IP_HEADER` | `x-real-ip`. Where the visitor's address is. Railway's edge overwrites it. Only safe while no other service runs in the same Railway environment: services of one environment reach each other without the edge |
| `PROXY_SECRET` | Secret, 32 characters or more. The same value as in Cloudflare. With it the API believes the visitor's address that the [website's server](website.md) sends |
| `EDGE_SECRETS` | Optional. The edge secret ring: the current and the previous secret, comma separated, each 32 characters or more. `PROXY_SECRET` keeps working as one of them. To change the secret without downtime: put `new,old` here, then set the new one in Cloudflare, then remove the old one |
| `ORIGIN_LOCK` | Optional, default `report` when hosted. API calls that skip the website's server are logged (`origin_direct_call`) and counted; `enforce` refuses them with `403 EDGE_REQUIRED`. See [the origin lock](#the-origin-lock). Back to `report` in a minute if something breaks |
| `MAX_IN_FLIGHT` | Optional, default `64`. Requests inside the app at once; more get `503 SERVER_BUSY` |
| `REQUEST_BUDGET_SECONDS` | Optional, default `15`. Then `504 TIMEOUT`; statements stop a second earlier. The tick has 55 |
| `RATE_LIMIT_STORE` | Optional, default `memory`. `postgres` when the API has [more than one copy](copies.md): the limits that protect passwords, emails, bookings and money are then counted for all of them together |
| `ALLOWED_HOSTS` | Optional, a JSON list. Leave it out: Railway already routes by host. With it, other `Host` headers get `400` (include Railway's health-check host) |
| `FORWARDED_ALLOW_IPS` | `100.64.0.0/10`. The proxies whose `X-Forwarded-Proto` is believed |
| `BOOKING_EXPIRY_INTERVAL_SECONDS` | `0`. Unanswered requests are closed by the [scheduled tick](#the-scheduled-tick) instead, which wakes the database far less often. Requests may close up to 30 minutes after their 48 hours |
| `JOBS_TOKEN` | Secret, 32 characters or more: `openssl rand -hex 32`. The same value as the GitHub secret of the [scheduled tick](#the-scheduled-tick). Without it the tick answers `404`. Not needed once the tick uses an API key |
| `SITE_URL` | `https://tour-packages.ara4eed21.workers.dev`. The website, for the links in emails |
| `NOTIFICATIONS_WORKER` | `inline` (the default). The API relays events in the background, and touches the database only when something is due within 15 minutes. `off` only with a separate `python -m app.worker` process |
| `S3_BUCKET`, `S3_REGION` | `tour-images`, `eu-central-1` |
| `S3_ENDPOINT_URL` | From Neon. Public: every image address starts with it |
| `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | Secret, from Neon. Without `S3_BUCKET`, images go to the server's disk and are lost at every restart |
| `S3_PRIVATE_BUCKET` | `media-private`. Required with `S3_BUCKET`: the API does not start without it. Raw uploads wait here until they are checked; private files stay here |
| `MEDIA_UPLOAD_MODE` | Optional, default `direct`: browsers send files straight to `media-private`. `proxy` sends them through the API instead (a fallback if the bucket's CORS fails) |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | The first admin. Remove the password after the first login |
| `EMAIL_SCRIPT_URL`, `EMAIL_SCRIPT_KEY` | Secret. Real emails, sent from a Gmail account: reset codes, booking notifications, error alerts. Without these or Mailjet's, emails are only logged. See [below](#turning-on-emails) |
| `MAILJET_API_KEY`, `MAILJET_SECRET_KEY`, `EMAIL_FROM` | A second way to send. When the Gmail script fails or reaches its daily limit, the email goes through Mailjet |
| `EMAIL_PROVIDERS` | Optional. The order to try them in, default `["gmail_script","mailjet"]`. A provider without its settings is left out |
| `RESET_EMAIL_DAILY_CAP`, `RESET_EMAIL_ACCOUNT_DAILY_CAP` | Optional, defaults `50` and `10`. Password reset emails per 24 hours, to everybody together and to one account. More are not sent, and reaching the total emails `ALERT_EMAIL`. Keep the total well below the email provider's day (100 at Gmail) |
| `NOTIFICATION_EMAIL_DAILY_CAP` | Optional, default `50`. Emails to one address per UTC day; more are recorded as skipped |
| `TRAVELER_EMAIL_DAILY_CAP` | Optional, default `20`. Emails per UTC day that one traveler's own actions can cause, to them and to others; more are recorded as skipped, and still appear on the website |
| `AUDIT_IP_RETENTION_DAYS`, `AUDIT_SESSION_RETENTION_DAYS`, `AUDIT_RETENTION_DAYS` | Optional, default `90`, `90` and `730`. Days until an audit entry loses its address and browser, until sign-ins and password resets are deleted, and until every other entry is |
| `AUDIT_SOURCE` | Optional, default `tour-marketplace`. The application's name in each audit entry |
| `ANALYTICS` | Optional, default `on`. `off` stops [counting visits and bookings](../analytics/README.md) without a deploy of code. What is stored stays, and is still cleaned up |
| `ANALYTICS_RAW_DAYS`, `ANALYTICS_DETAIL_MONTHS`, `ANALYTICS_MAX_ROWS` | Optional, default `90`, `25` and `600000`. Days raw events are kept, months detailed totals and the offer history are, and how many raw events there may be before the oldest go early |
| `SEARCH_AI` | Optional, default `off`. `on` lets Cloudflare Workers AI work out the meaning of each tour for the [sentence search](../search/README.md). It needs the next two, or the API doesn't start. `off` stops all use of the AI, and tours are still indexed by their words |
| `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_AI_TOKEN` | The account, and a secret token from Cloudflare → **AI → Workers AI → Use REST API**. The token can only use Workers AI |
| `PAYMENTS` | Optional, default `off`. `test` or `live` turns on [online payments](../payments/README.md#switch-on-paymobs-test-mode), for providers an admin switched on. The API doesn't start without Paymob's five values, or with keys of the other mode. `live` is for after PY5. Refunds wait while it is `off`: check Admin → **Payments** → Refund on its way first |
| `PAYMOB_SECRET_KEY`, `PAYMOB_PUBLIC_KEY`, `PAYMOB_API_KEY`, `PAYMOB_HMAC_SECRET` | Secret, from Paymob's dashboard, all of the same mode |
| `PAYMOB_INTEGRATION_IDS` | The numbers of the payment integrations (card, wallet), comma separated |
| `PAYOUT_DETAILS_KEY` | Secret, optional. Encrypts the bank accounts of providers: at least 32 random characters, for example from a password manager. Without it nobody can save one. **Keep a copy in your password manager:** without the key the saved accounts can't be read, and the providers have to enter them again. To replace it, set `new,old` |
| `ALERT_EMAIL` | Optional, needs one of the two above. Who gets an email about unexpected errors, about notification emails that could not be delivered, about payments that need a person (each at most once an hour), and about a database that fills up or booking counts that are wrong |
| `DATABASE_LIMIT_MB` | Optional, default `1000`: what Neon's Free plan holds. `ALERT_EMAIL` hears about it once a week from 70% and every day from 85%. Change it with the plan; `0` turns it off |
| `CORS_ORIGINS` | Leave it out. Our website reaches the API through its own address. This is a JSON list of other websites that may call the API with a visitor's cookie |

The API refuses to start when hosted with the example secret, insecure cookies, a local database or a `CORS_ORIGINS` address that is not `https`.

## The origin lock

With `ORIGIN_LOCK=enforce`, API calls must come through the website's address. The health checks, `/metrics`, the tick, `/docs` and calls with an API key still work on Railway's address. To turn it on:

1. Check that the website's calls carry the secret: in Railway's log, the lines of your own clicks on the website say `"edge": true`. If they say `false`, fix [the secret](website.md#the-first-setup) first, or the lock takes the website down.
2. Railway → Variables: `ORIGIN_LOCK` = `enforce`.
3. Open a tour on the website, run **Actions → Jobs** once, and open `/api/v1/tours` on Railway's address: it must answer `403 EDGE_REQUIRED`.

If anything breaks, set it back to `report`.

## Turning on emails

From a Gmail account, for testing. It needs no domain, and Google allows 100 recipients a day:

1. At [script.google.com](https://script.google.com), create a project and replace its code with [gmail_sender.gs](../../backend/scripts/gmail_sender.gs).
2. Run `setup` once and allow the script to send email as you. Google warns that the app is not verified, because it is your own. The execution log then shows the key.
3. **Deploy → New deployment → Web app**, execute as **Me**, access for **Anyone**. The API has no Google account, so the key is what keeps others out. Copy the web app's address.
4. In Railway → Variables, set `EMAIL_SCRIPT_URL`, `EMAIL_SCRIPT_KEY` and `ALERT_EMAIL` (where alerts go).
5. Ask for a password reset for an account with your address. If nothing arrives, see [incidents](incidents.md).

Whoever has both the address and the key can send emails as that Gmail account, but cannot read it. If they leak, run `setup` again and update Railway. To stop it completely, archive the deployment.

For real customers, use a domain and [Mailjet](https://www.mailjet.com): confirm the sender under **Senders & Domains**, and set `MAILJET_API_KEY`, `MAILJET_SECRET_KEY` and `EMAIL_FROM`. The Mailjet connection has not been used with a real account yet.

## The scheduled tick

The website's Worker on Cloudflare calls `POST /internal/tick` with an API key every 30 minutes, at :05 and :35 ([jobs.ts](../../frontend/worker/jobs.ts), the schedule is `triggers` in [wrangler.jsonc](../../frontend/wrangler.jsonc)). It tries for over a minute while the server wakes up. [jobs.yml](../../.github/workflows/jobs.yml) on GitHub does the same as a backup, only 4 to 11 hours apart because GitHub starts it late, and asks `/ready` first (a failure emails whoever last changed its schedule). The tick closes unanswered booking requests, closes what a suspended provider left open (`suspended_requests`), queues reminders for tomorrow's tours and for reviews, sends any notification emails still due, removes old notification data, deletes sign-ins that ended over a week ago (`old_sign_ins_deleted`), once a day compares the stored booking counts with the bookings (`counts_wrong`) and looks how full the database is, [tidies the audit log](../audit/README.md#retention) (the three `audit_*` counts), [seals new audit entries](../audit/README.md#tamper-evidence) (`audit_sealed`), processes uploads still waiting (`media_processed`), [cleans up uploads](../media/README.md#lifecycle) that expired, failed or were removed (`media_deleted`, `media_reset`, `media_raw_swept`), makes the smaller sizes of photos from before the media service (`media_backfilled`, `media_backfill_left`, 0 once done), and on Monday's first tick lists the buckets for files nobody knows (`media_keys_checked`, `media_orphans`; each orphan is a `media_orphan_found` line in the Railway log), corrects the "from" price of tours whose cheapest date sold out or started (`from_prices`, only when there were any), puts [the search index](../search/README.md) right where tours changed (`search_changed` and `search_deleted`, only when there were any), and computes [the analytics totals](../analytics/README.md#the-scheduled-jobs) (`analytics_rollup`, the days computed, `analytics_history`, the offers that changed, and `analytics_cleanup`, the rows deleted). With [payments](../payments/README.md) on, it also fetches the exchange rate about once a day (`exchange_rate`) and closes bookings that nobody paid for (`payment_timeouts`), finds payments whose message never came (`late_payments`), and sends refunds that are due (`refunds_handled`; most were sent within seconds already). Its answer also has `audit_head`, which the GitHub workflow prints together with the names of failed jobs (its log is public, so no counts): keep it as the outside witness of the audit log. It answers with how many of each it did; `-1` means that job failed and the log says why. `failed_items` has, by job, how many things it could not handle while the rest went on, and `skipped` the jobs that no time was left for.

1. Railway → Variables: `BOOKING_EXPIRY_INTERVAL_SECONDS` = `0`.
2. The website → Admin → **API keys**: a key named "Cloudflare scheduled jobs" that may **Run scheduled jobs**. Copy it.
3. Cloudflare → **Workers & Pages → tour-packages → Settings → Variables and Secrets → Add**: type **Secret**, name `JOBS_API_KEY`, the key as its value. Deploy.
4. After the next :05 or :35, look at **Settings → Trigger Events → View events**: the run succeeded. The API keys page says when the key was last used. A new or changed schedule can take 15 minutes to start.
5. The backup: a second key named "GitHub scheduled jobs", saved in GitHub → the repository → **Settings → Secrets and variables → Actions** as `JOBS_API_KEY`. Without it the workflow uses the older `JOBS_TOKEN`, the same value in GitHub and Railway. Then **Actions → Jobs → Run workflow** once. Both steps should pass.

A job that fails sends an email to `ALERT_EMAIL` ([what to do](incidents.md#background-work-is-failing)), and makes the run red in Cloudflare and GitHub. Nobody gets an email when Cloudflare's runs can't reach the API at all. The jobs then run only as often as GitHub's backup.

GitHub turns a schedule off after 60 days without activity in the repository. Turn it on again under **Actions → Jobs → Enable workflow**.

**Why not more often.** Each run keeps the server and the database awake for 5 to 10 minutes. Every 30 minutes that is at most about 250 server hours a month (under $2 of Railway's $5, at the full 0.5 GB) and about 35 of Neon's 100 compute hours, at its smallest size. Visitors come on top. Every 10 minutes would keep both awake all the time and use up Neon's hours before the month ends.

## Staying awake

Without sleep the first visitor doesn't wait, and an outage can be told from a nap. **Only once the service is on Railway's Free plan** (the trial ends around 11 January 2027), because it uses up the trial's credit faster:

1. Railway → the service → Settings → Deploy: turn **Serverless** off, and redeploy.
2. Then turn on the parts of [monitoring](monitoring.md#setting-it-up) that keep the server awake.
3. Look at Railway → Usage each day for a week, and at Memory on Grafana's dashboard. We expect $1.50 to $3 of the monthly $5. If the estimate for the month goes over $4, turn Serverless on again, and remove the scrape job and the outside check in Grafana.
4. Look at Neon → Usage in the same week. Nothing asks the database while nobody visits, so its compute hours should grow no faster than before. `BOOKING_EXPIRY_INTERVAL_SECONDS` has to stay `0` for that.

## Limits of the free plans

- Railway: $5 of usage a month. When it is used up, the API stops until the next month. Nothing is billed.
- Until it [stays awake](#staying-awake), the API sleeps after 5 to 10 idle minutes. The next request is slow, and may even get a `502` once.
- While it sleeps, nothing runs. The next tick or request wakes it, and it then sends whatever was waiting.
- Neon: 1 GB database, 5 GB of files (both buckets together), 100 compute hours a month, and a restore window of 6 hours. Neon stores bucket lifecycle rules but does not run them: the `media_cleanup` job does that work.
