# When something is wrong

Every answer has an `X-Request-ID` header, and errors repeat it as `request_id`. Search for it in Railway → the service → **Observability**: each request is one JSON line, and errors have their traceback under the same id. Grafana shows [its steps](monitoring.md#finding-the-cause-of-an-error).

| What you see | Likely reason | What to do |
| --- | --- | --- |
| The first request is slow or gets a `502` | The free server was asleep | Nothing |
| `/health` works, `/ready` says `DB_UNAVAILABLE` | Neon is down, or its free hours are used up | Neon → project → Usage, and neonstatus.com |
| The deploy never gets healthy | A migration or a setting | Read the deploy log. A wrong setting is named there. `lock timeout`: something was reading the table the whole time, such as the backup. Deploy again later. `violates check constraint` or `violates foreign key constraint`: a row breaks a new rule, and has to be corrected first. The version before keeps running. [Roll back](rollback.md) |
| `503 DB_UNAVAILABLE` everywhere, and the email "The database can't be reached" | As above, or it restarted. `db_unavailable` in the logs names the error | As above. After a restart it works again by itself, within a minute |
| Uploads fail with `500`, and the email names `/media/…/complete` | The bucket refuses our key, or it is gone | Compare `S3_…` in Railway with Neon → Object storage |
| Uploads fail with `502 UPSTREAM_UNAVAILABLE` | The photo bucket is down | `media_storage_unavailable` in the logs; neonstatus.com. Everything else works |
| `500 INTERNAL_ERROR` | A bug | Search the logs for the request id |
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
| "Paying online is paused" on the payment page | There is no exchange rate from the last 3 days | Admin → **Settings** → Exchange rate. If a rate waits there because it moved by more than 20%, check it elsewhere and confirm it. Otherwise look for `exchange_rate_failed` in the logs: the free service is down |
| Nobody can open Paymob's page (`409 PAYMENT_UNAVAILABLE`) | Paymob is down, or refuses our keys (then there is an email too) | `payment_results_total{source="start"}` in `/metrics` says `unavailable` or `refused`. For `refused`, compare the keys and the integration numbers with [the list](../payments/README.md#switch-on-paymobs-test-mode) |
| A refund stays on its way | Payments are off or in the other mode, or Paymob doesn't answer | Refunds wait while `PAYMENTS` is `off`, and one from test mode is never sent in live mode. `refund_result` in the logs and `payment_results_total{source="refund"}` say how each try ended |
| Somebody paid and the booking still waits | Paymob's message is late, or its signature is refused | The traveler opens the payment page from the email again: it asks Paymob. The scheduled job asks too, after the deadline. Many `payment_callback_refused` in the logs mean that `PAYMOB_HMAC_SECRET` is wrong |
| Data is gone or wrong | A bug or a mistake | Under 6 hours ago: [Neon's own restore](rollback.md#the-data-is-broken). Longer: [the daily copy](backups.md#restoring) |
| GitHub emails that **Backup** failed | The step that failed says why | [When it fails](backups.md#when-it-fails) |
| Notifications stopped arriving | An event or email is `dead` | See [dead events and emails](#dead-events-and-emails) |

## Dead events and emails

Every change publishes an event; the worker turns it into notifications, and each email is tried up to 6 times over about 5 hours, through Gmail and then Mailjet.

- **An event is dead** (5 failed tries): `event_dead` in the logs. Admin → Notifications → Dead events (`GET /api/v1/admin/events?status=dead`) lists them with the error, such as `TemplateError: booking_accepted.email.body` (a template needs data the event does not have). Fix the cause and deploy, then press **Retry** there (`POST /api/v1/admin/events/{id}/retry`).
- **An email is dead**: `delivery_dead` in the logs, with the delivery id, provider and error code. `bad_address` or a Mailjet `4xx` will not get better. A run of `http_401`, `wrong_key` or `no_script` means the provider's settings are wrong: fix them in Railway. On the website, Admin → Notifications with the status "Gave up" lists them, and a click on one shows every try. Once the cause is fixed, **Retry** sends one again. The same in the API: `GET /api/v1/admin/notifications?status=dead`, `GET /api/v1/admin/notifications/{id}` and `POST /api/v1/admin/notifications/{id}/retry`. After 30 days the address is removed and it can no longer be retried.
- **Both providers are out of quota**: emails wait until after midnight UTC and are then sent. They do not go dead for that.

## Background work is failing

The email "Background work is failing" lists what went wrong since the last one. The same problem is reported at most once a day (UTC). Look in the Railway log soon: the Free plan keeps it for 3 days.

| The email says | Look for in the log | Then |
| --- | --- | --- |
| The job ... failed | `job_failed` | It runs again within 30 minutes. An error that stays is a bug, or a service it needs is down |
| The job ... could not handle some items | `booking_close_failed`, `payment_ask_failed` or `ledger_catch_up_failed`, with the id | The others went on, and these are tried in every run. One that keeps failing needs a fix |
| The job ... was skipped 3 times | `job_skipped` | The jobs before it are slow. Nothing is lost, but it falls behind |
| An event ... was given up | `event_dead` | See [dead events](#dead-events-and-emails) |
| The worker failed 5 times in a row | `worker_failed` | Usually the database: look at Neon and at `/ready` |

"Some payments can't be settled" comes from the daily check of the money. A booking ended, or a refund was sent, and the ledger couldn't record it. The provider sees an old balance and isn't paid for it. No money is lost: once the cause is fixed, the next run records it.

## The database is filling up

The email comes once a week from 70% of `DATABASE_LIMIT_MB` and every day from 85%. When Neon's limit is reached it refuses every write that needs space. Deleting still works.

1. Neon → SQL Editor, the largest tables: `SELECT relname, pg_size_pretty(pg_total_relation_size(oid)) FROM pg_class WHERE relkind = 'r' ORDER BY pg_total_relation_size(oid) DESC LIMIT 10;`
2. If one is much larger than expected, look for the reason first: a clean-up job that fails (`job_failed`), or somebody who abuses a form.
3. If it is real growth, move to a larger plan and set `DATABASE_LIMIT_MB` to its size.

## Some booking counts are wrong

The daily check compares the places taken on each date (`tour_dates.reserved_capacity`) and the bookings of each tour (`tours.booking_count`) with the bookings themselves. The email and `counts_wrong` in the log name the rows. It is a bug, or somebody changed a row by hand.

1. For a date, close it for new bookings while you look, if it is in the future. Too few taken places means that it can be sold twice.
2. Find out what changed it, in the audit log. Otherwise it happens again.
3. Neon → SQL Editor: count again. Run each block as a whole, so that no booking gets in between. The first is for a date, the second for a tour.

```sql
BEGIN;
SELECT id FROM tour_dates WHERE id = '…' FOR UPDATE;
UPDATE tour_dates SET reserved_capacity = (
  SELECT coalesce(sum(number_of_travelers), 0) FROM bookings
  WHERE tour_date_id = tour_dates.id AND status NOT IN ('rejected', 'cancelled', 'expired')
) WHERE id = '…';
COMMIT;
```

```sql
BEGIN;
SELECT id FROM tours WHERE id = '…' FOR UPDATE;
UPDATE tours SET booking_count = (
  SELECT count(*) FROM bookings
  WHERE tour_id = tours.id AND status IN ('accepted', 'completed', 'no_show')
) WHERE id = '…';
COMMIT;
```

A date that is overbooked refuses the new number (`reserved_in_range`): raise its capacity, or cancel a booking first.

## A payment needs a person

The email names the booking. Admin → **Bookings** → the booking shows the payment, each try, and Paymob's order and transaction numbers.

- **Paymob refused a refund:** the email comes with the first refusal. It is tried once a day, five times in all. Look the transaction up in Paymob's dashboard for the reason, such as a balance that is too low or an age limit, and ask Paymob's support if it isn't clear. If the bank already disputes the payment, ask Paymob before you do anything.
- **A refund needs a decision** (Admin → **Payments** → Needs attention): it was refused five times, Paymob never said how it ended, or another amount went back than we know of, such as a refund somebody made in Paymob's dashboard. After a try without an answer you can decide half an hour later, because the money may still be on its way. If a second payment was to go back but Paymob doesn't know the first one, compare the order there with the booking before you send anything. Look the transaction up there first. Then, on the booking: **Try again** asks Paymob again and sends it only if nothing went back. **I solved it myself** saves the amount Paymob says went back, or that you returned it another way. Later refunds of the same payment wait until you decide.
- **Paid after it had closed, or paid twice:** nothing to do. All of it goes back by itself, and the traveler gets an email.
- **A payment message doesn't fit its payment:** its amount, currency, integration or mode is another one than we asked for. Nothing was applied. Look at the order in Paymob's dashboard. If the money is there and right, the numbers in `PAYMOB_INTEGRATION_IDS` are probably incomplete: add the missing one, and let the traveler open the payment page again. Otherwise refund it.
- **The money of some payments doesn't add up** (`ledger_mismatch`): the daily check found payments whose rows in `ledger_transfers` don't fit the payment, its refunds and its shares. Don't pay those providers out. It is a bug, or somebody changed a row by hand: compare the rows of the payment named in the email with its booking. Never change a row. `ledger_catch_up_failed` in the logs is a payment whose rows couldn't be added, with the reason.
- **A provider reports a problem with a payout:** Admin → **Payouts** → Needs attention shows what they wrote. Look for the bank reference in your bank. If the money is on its way or arrived, **Answer the provider**. If it came back or never left, **Cancel this receipt** and pay again. Never pay a second time without cancelling the first receipt.
- **A receipt has the wrong amount, day or reference:** it can't be edited. Cancel it, prepare the payout again and enter the same transfer. If the amount sent was wrong, first settle that with the provider through the bank.
- **The total of a payout isn't the sum of its bookings** (`payout_total_wrong`): a bug, or a row changed by hand. Compare its rows in `payout_lines` before you pay that provider again.
- **An exchange rate needs your confirmation:** compare it with another source, then confirm it under Admin → **Settings**.

Kinds of email that are about everybody, such as the exchange rate, come at most once an hour. Those about one payment come once each.

**"Bank accounts can't be saved or read right now"** (`409 PAYOUT_DETAILS_UNAVAILABLE`): `PAYOUT_DETAILS_KEY` is missing in Railway, or `payout_details_unreadable` in the logs says that an account was saved with a key that isn't in it any more. Put that key back after a comma. If it is lost, ask the provider to save the account again.

## A secret leaked

- **A Paymob key or the HMAC secret:** make a new one in Paymob's dashboard, then update Railway. With the HMAC secret alone, somebody who also knows an order's number could make a booking look paid: compare Paymob's list of transactions with the paid bookings since then. With the secret key they could refund payments, so do that one first.
- **`PAYOUT_DETAILS_KEY`:** it only helps somebody who also has the database or a backup. In Railway, set it to `new,old`. Accounts saved from then on use the new one. Older ones keep the old one until the provider saves the account again, so keep it in the list.
- **Database password:** Neon → Roles → reset it, then update `DATABASE_URL` in Railway.
- **The backup's password (`backup_reader`):** Neon → SQL Editor: `ALTER ROLE backup_reader PASSWORD '…';`, then update `BACKUP_DATABASE_PASSWORD` in the backups repository.
- **`BACKUP_PASSPHRASE`:** set a new one in the backups repository. Copies made before still need the old one: delete those runs, or keep the old one until they expire.
- **`JWT_SECRET`, or a key in `JWT_KEYS`:** replace it in Railway, and in `JWT_KEYS` remove the leaked key completely instead of leaving it as `accepting`. All its access tokens end with the deploy, and people stay signed in through their refresh cookie.
- **Image bucket key:** Neon → Connect → Storage → rotate, then update Railway.
- **The edge secret (`EDGE_SECRET`, `PROXY_SECRET`):** make a new one. In Railway, set `EDGE_SECRETS` to `new,old` and wait for the deploy; set the new one as `EDGE_SECRET` in Cloudflare; then set `EDGE_SECRETS` to the new one alone and remove `PROXY_SECRET`. In another order the website is down in between, because the API refuses calls without a secret it knows.
- **`TURNSTILE_SECRET`:** Cloudflare → Turnstile → the widget → rotate the secret key, then update Railway.
- **An API key:** Admin → API keys → Revoke, then make a new one.
- **Email script key:** run `setup` in the Google script again, then update `EMAIL_SCRIPT_KEY` in Railway.
- **`JOBS_TOKEN`:** make a new one and save it in Railway and as the GitHub secret.
- **An admin's account:** suspend it as another admin, then use `create_admin.py --reset-password` ([how](deploy.md)).

## Watching it

[Grafana](monitoring.md) watches the site from outside and reads `/metrics`, and [each of its alerts](alerts.md) says what to do. Until it is [set up](monitoring.md#setting-it-up), and besides it, these report problems by themselves:

- **The API or its database is down:** the [Jobs](../../.github/workflows/jobs.yml) workflow asks `/ready` a few times a day, and GitHub emails the person who last changed its schedule when that fails. It is not more often because each check wakes the free server and uses Neon's hours. GitHub turns the schedule off after 60 days without activity in the repository: turn it on again under **Actions → Jobs**.
- **A request ended in an unexpected error:** the API emails `ALERT_EMAIL` with the request id, at most once an hour. This needs [emails](deploy.md#turning-on-emails) to be on. The hour starts again when the server restarts.
- **Background work failed:** the API emails `ALERT_EMAIL`, each problem at most once a day. See [above](#background-work-is-failing).
- **The database fills up, or its booking counts are wrong:** the API looks once a day and emails `ALERT_EMAIL`. See [above](#the-database-is-filling-up).
- **A payment or the exchange rate needs a person:** see [above](#a-payment-needs-a-person). `payment_results_total` in `/metrics` counts what Paymob said, by source and outcome.
- **Notification emails could not be delivered:** the API emails `ALERT_EMAIL` how many, also at most once an hour, and separately from the errors above. See [dead events and emails](#dead-events-and-emails). When every email provider is down, this email cannot arrive either: the log and `/metrics` still say it.
