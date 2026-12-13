# When something is wrong

Every answer has an `X-Request-ID` header, and errors repeat it as `request_id`. Search for it in Railway → the service → **Observability**: each request is one JSON line, and errors have their traceback under the same id.

| What you see | Likely reason | What to do |
| --- | --- | --- |
| The first request is slow or gets a `502` | The free server was asleep | Nothing |
| `/health` works, `/ready` says `DB_UNAVAILABLE` | Neon is down, or its free hours are used up | Neon → project → Usage, and neonstatus.com |
| The deploy never gets healthy | A migration or a setting | Read the deploy log. A wrong setting is named there. [Roll back](rollback.md) |
| `500 INTERNAL_ERROR` | A bug, or the image bucket refuses | Search the logs for the request id |
| Railway says the service is stopped | The month's $5 is used up, or the 30-day trial ended | Railway → Usage. After the trial, choose the Free plan and redeploy |
| Nobody gets emails | `email_failed` in the logs has an error code | `no_script`: the Google script's deployment is gone or not open to anyone. `wrong_key`: `EMAIL_SCRIPT_KEY`. `daily_limit`: Gmail's 100 a day. `script_failed`: look under **Executions** in the script. If the log says `email_sent`, look in the spam folder |
| Many `429` for everybody | All visitors share one address | Check that `PROXY_SECRET` is the same in Railway and [Cloudflare](website.md), then `CLIENT_IP_HEADER`, and `ip_address` in the audit log |
| The website opens, but says it can't reach the server | The API is down | Open `/ready` of the API |
| The website opens, but everything says "Something went wrong on our side" without a reference | The website's 100,000 requests of the day are used up | Cloudflare → the Worker → Metrics. It works again at midnight UTC |
| Requests are not closed after 48 hours | `booking_expiry_failed` or `booking_close_failed` in the logs | Read the traceback |

## A secret leaked

- **Database password:** Neon → Roles → reset it, then update `DATABASE_URL` in Railway.
- **`JWT_SECRET`:** replace it in Railway. All access tokens end at once.
- **Image bucket key:** Neon → Connect → Storage → rotate, then update Railway.
- **`PROXY_SECRET`:** make a new one and save it in Railway and in Cloudflare. Until both match, visitors of the website share one rate limit.
- **Email script key:** run `setup` in the Google script again, then update `EMAIL_SCRIPT_KEY` in Railway.
- **An admin's account:** suspend it as another admin, then use `create_admin.py --reset-password` ([how](deploy.md)).

## Watching it

`/metrics` has request counts and timings for Prometheus. Two things report problems by themselves:

- **The API or its database is down:** the [Uptime](../../.github/workflows/uptime.yml) workflow asks `/ready` every 3 hours, and GitHub emails the person who last changed its schedule when that fails. It is not more often because each check wakes the free server and uses Neon's hours. GitHub turns the schedule off after 60 days without activity in the repository: turn it on again under **Actions**.
- **A request ended in an unexpected error:** the API emails `ALERT_EMAIL` with the request id, at most once an hour. This needs [emails](deploy.md#turning-on-emails) to be on. The hour starts again when the server restarts.

Before real customers arrive, use a monitoring service that checks every minute, on a plan that does not sleep.
