# When something is wrong

Every answer has an `X-Request-ID` header, and errors repeat it as `request_id`. Search for it in Railway → the service → **Observability**: each request is one JSON line, and errors have their traceback under the same id.

| What you see | Likely reason | What to do |
| --- | --- | --- |
| The first request is slow or gets a `502` | The free server was asleep | Nothing |
| `/health` works, `/ready` says `DB_UNAVAILABLE` | Neon is down, or its free hours are used up | Neon → project → Usage, and neonstatus.com |
| The deploy never gets healthy | A migration or a setting | Read the deploy log. A wrong setting is named there. [Roll back](rollback.md) |
| `500 INTERNAL_ERROR` | A bug, or the image bucket refuses | Search the logs for the request id |
| Railway says the service is stopped | The month's $5 is used up, or the 30-day trial ended | Railway → Usage. After the trial, choose the Free plan and redeploy |
| Nobody gets emails | `email_provider_failed` or `email_failed` in the logs has an error code. `delivery_dead` means one email gave up; see below | `no_script`: the Google script's deployment is gone or not open to anyone. `wrong_key`: `EMAIL_SCRIPT_KEY`. `daily_limit`: Gmail's 100 a day. `script_failed`: look under **Executions** in the script. If the log says `email_sent`, look in the spam folder |
| The website says "Please use the website's address" everywhere (`403 EDGE_REQUIRED`) | The website's server and the API don't have the same secret | Set `ORIGIN_LOCK` to `report` in Railway, which brings the website back. Then set the same secret in both ([how](website.md#the-first-setup)) |
| Nobody can register (`403 HUMAN_CHECK_FAILED`) | The website was built without the site key, or for another widget | Remove `TURNSTILE_SECRET` in Railway, then follow [the steps](website.md#turning-on-the-bot-check) again |
| Somebody says they are blocked | Their address is on the list, perhaps by itself after many failed sign-ins | Admin → **Blocked addresses** → **Unblock** |
| Many `429` for everybody | All visitors share one address | Check that the edge secret is the same in Railway and [Cloudflare](website.md), then `CLIENT_IP_HEADER`, and `ip_address` in the audit log |
| The website opens, but says it can't reach the server | The API is down | Open `/ready` of the API |
| The website opens, but everything says "Something went wrong on our side" without a reference | The website's 100,000 requests of the day are used up | Cloudflare → the Worker → Metrics. It works again at midnight UTC |
| Requests are not closed after 48 hours | The tick did not run, or `booking_close_failed` in the logs | Cloudflare → the Worker → Settings → **Trigger Events** → View events: did the last run succeed? Its error is in **Observability** ([setup](deploy.md#the-scheduled-tick)). Then read the traceback in Railway |
| The scheduled jobs fail with `404` | The API key in `JOBS_API_KEY` (one in Cloudflare, another in GitHub) was revoked or expired, or may not run jobs | Make a new one ([how](deploy.md#the-scheduled-tick)) |
| Accepted trips don't complete by themselves | The tick did not run, or a traveler reported a problem (the booking is held) | As above. Held bookings: Admin → Bookings → **Needs attention**: read the note, then complete it, mark a no-show, cancel it or release the hold |
| Data is gone or wrong | A bug or a mistake | Under 6 hours ago: [Neon's own restore](rollback.md#the-data-is-broken). Longer: [the daily copy](backups.md#restoring) |
| GitHub emails that **Backup** failed | The step that failed says why | [When it fails](backups.md#when-it-fails) |
| Notifications stopped arriving | An event or email is `dead` | See [dead events and emails](#dead-events-and-emails) |

## Dead events and emails

Every change publishes an event; the worker turns it into notifications, and each email is tried up to 6 times over about 5 hours, through Gmail and then Mailjet.

- **An event is dead** (5 failed tries): `event_dead` in the logs. Admin → Notifications → Dead events (`GET /api/v1/admin/events?status=dead`) lists them with the error, such as `TemplateError: booking_accepted.email.body` (a template needs data the event does not have). Fix the cause and deploy, then press **Retry** there (`POST /api/v1/admin/events/{id}/retry`).
- **An email is dead**: `delivery_dead` in the logs, with the delivery id, provider and error code. `bad_address` or a Mailjet `4xx` will not get better. A run of `http_401`, `wrong_key` or `no_script` means the provider's settings are wrong: fix them in Railway. On the website, Admin → Notifications with the status "Gave up" lists them, and a click on one shows every try. Once the cause is fixed, **Retry** sends one again. The same in the API: `GET /api/v1/admin/notifications?status=dead`, `GET /api/v1/admin/notifications/{id}` and `POST /api/v1/admin/notifications/{id}/retry`. After 30 days the address is removed and it can no longer be retried.
- **Both providers are out of quota**: emails wait until after midnight UTC and are then sent. They do not go dead for that.

## A secret leaked

- **Database password:** Neon → Roles → reset it, then update `DATABASE_URL` in Railway.
- **The backup's password (`backup_reader`):** Neon → SQL Editor: `ALTER ROLE backup_reader PASSWORD '…';`, then update `BACKUP_DATABASE_PASSWORD` in the backups repository.
- **`BACKUP_PASSPHRASE`:** set a new one in the backups repository. Copies made before still need the old one: delete those runs, or keep the old one until they expire.
- **`JWT_SECRET`:** replace it in Railway. All access tokens end at once.
- **Image bucket key:** Neon → Connect → Storage → rotate, then update Railway.
- **The edge secret (`EDGE_SECRET`, `PROXY_SECRET`):** make a new one. In Railway, set `EDGE_SECRETS` to `new,old` and wait for the deploy; set the new one as `EDGE_SECRET` in Cloudflare; then set `EDGE_SECRETS` to the new one alone and remove `PROXY_SECRET`. In another order the website is down in between, because the API refuses calls without a secret it knows.
- **`TURNSTILE_SECRET`:** Cloudflare → Turnstile → the widget → rotate the secret key, then update Railway.
- **An API key:** Admin → API keys → Revoke, then make a new one.
- **Email script key:** run `setup` in the Google script again, then update `EMAIL_SCRIPT_KEY` in Railway.
- **`JOBS_TOKEN`:** make a new one and save it in Railway and as the GitHub secret.
- **An admin's account:** suspend it as another admin, then use `create_admin.py --reset-password` ([how](deploy.md)).

## Watching it

`/metrics` has request counts and timings for Prometheus, and the state of the notifications: `notifications_queue_depth` by status, `outbox_oldest_pending_seconds` and `outbox_events_total` by type and outcome. The two gauges are from the last time the worker ran. Three things report problems by themselves:

- **The API or its database is down:** the [Jobs](../../.github/workflows/jobs.yml) workflow asks `/ready` a few times a day, and GitHub emails the person who last changed its schedule when that fails. It is not more often because each check wakes the free server and uses Neon's hours. GitHub turns the schedule off after 60 days without activity in the repository: turn it on again under **Actions → Jobs**.
- **A request ended in an unexpected error:** the API emails `ALERT_EMAIL` with the request id, at most once an hour. This needs [emails](deploy.md#turning-on-emails) to be on. The hour starts again when the server restarts.
- **Notification emails could not be delivered:** the API emails `ALERT_EMAIL` how many, also at most once an hour, and separately from the errors above. See [dead events and emails](#dead-events-and-emails). When every email provider is down, this email cannot arrive either: the log and `/metrics` still say it.

Before real customers arrive, use a monitoring service that checks every minute, on a plan that does not sleep.
