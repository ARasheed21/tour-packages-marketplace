# When something is wrong

Every answer has an `X-Request-ID` header, and errors repeat it as `request_id`. Search for it in Railway → the service → **Observability**: each request is one JSON line, and errors have their traceback under the same id.

| What you see | Likely reason | What to do |
| --- | --- | --- |
| The first request is slow or gets a `502` | The free server was asleep | Nothing |
| `/health` works, `/ready` says `DB_UNAVAILABLE` | Neon is down, or its free hours are used up | Neon → project → Usage, and neonstatus.com |
| The deploy never gets healthy | A migration or a setting | Read the deploy log. A wrong setting is named there. [Roll back](rollback.md) |
| `500 INTERNAL_ERROR` | A bug, or the image bucket refuses | Search the logs for the request id |
| Railway says the service is stopped | The month's $5 is used up, or the 30-day trial ended | Railway → Usage. After the trial, choose the Free plan and redeploy |
| Nobody gets reset emails | `email_failed` in the logs has the status | 401: the Brevo key. 400: the sender is not verified |
| Many `429` for everybody | All visitors share one address | Check `CLIENT_IP_HEADER`, and `ip_address` in the audit log |
| Requests are not closed after 48 hours | `booking_expiry_failed` or `booking_close_failed` in the logs | Read the traceback |

## A secret leaked

- **Database password:** Neon → Roles → reset it, then update `DATABASE_URL` in Railway.
- **`JWT_SECRET`:** replace it in Railway. All access tokens end at once.
- **Image bucket key:** Neon → Connect → Storage → rotate, then update Railway.
- **An admin's account:** suspend it as another admin, then use `create_admin.py --reset-password` ([how](deploy.md)).

## Watching it

`/metrics` has request counts and timings for Prometheus. There are no alerts yet: add an uptime check on `/ready` and alerts on `5xx` answers before real customers arrive. A check every few minutes keeps the free server awake, which also uses Neon's hours.
