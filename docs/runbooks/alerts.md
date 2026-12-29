# Alerts

One part for each alert of Grafana ([the rules](../../infra/grafana/alerts.yml)). "Now" is an outage; "today" can wait until the morning. The [dashboard](monitoring.md) shows the time around it.

Alerts for one request, a payment or a job that failed come from the API itself: [when something is wrong](incidents.md).

## ApiDown

**Now.** `/health` gave no good answer to two of three places in the world in their last try. The website still opens, but shows no tours after its copies run out.

1. Railway → the service. Is a deploy running or did one just fail? [Roll back](rollback.md).
2. **Stopped**, with nothing deployed: Railway → Usage. When the month's $5 are used up, only a paid plan or the next month brings it back.
3. **Crashed** or restarting: read the end of the log. `Killed` or no last words: out of memory. Look at Memory on the dashboard.
4. Running, and `/health` opens for you: it was a problem on the way. Look at [status.railway.com](https://status.railway.com).

## WebsiteDown

**Now.** The home page didn't open for 20 minutes. It is on Cloudflare, so the API may be fine.

1. Open it yourself. An error page of Cloudflare has a number: `1027` means that the day's 100,000 requests are used up, and it works again at midnight UTC.
2. Cloudflare → Workers & Pages → tour-packages → Deployments: after a bad build, roll back to the one before.

## ManyErrors

**Now.** Over 7% of the last hour's requests ended in an error of ours, and still do. At this speed one day uses up all the errors we allow in 14 days.

1. The list of errors on the dashboard: is it one type, or one `route`?
2. Did it start with a blue band "New version or restart" in the charts? [Roll back](rollback.md) first, and look for the reason afterwards.
3. `DB_UNAVAILABLE`, or errors with `connect`: Neon → project → Usage, and [neonstatus.com](https://neonstatus.com).
4. `504`: something is slow. Open a trace of such a request ([how](monitoring.md#finding-the-cause-of-an-error)): the longest bar is the reason.
5. `503 SERVER_BUSY`: more visitors than the server can take, or a flood. See `gateway_rejections_total` and [blocked addresses](incidents.md).

## SomeErrors

**Today.** Over 3% failed in the last 6 hours. Do the same as for [ManyErrors](#manyerrors). It is usually one route that fails for everybody who uses it.

## JobsStopped

**Today.** The scheduled jobs had no good run for over 2 hours. Requests don't expire, trips don't complete, and payments aren't checked a second time. Nothing is lost: the next run does it all.

1. Cloudflare → the Worker → Settings → Trigger Events → View events. `404` means that the key in `JOBS_API_KEY` is wrong or gone: [make a new one](deploy.md#the-scheduled-tick).
2. No events at all: the schedule is gone. Deploy the website again.
3. Meanwhile run them by hand: GitHub → Actions → **Jobs** → Run workflow.

## JobsFailed

**Now.** In the last run most jobs crashed, or none could start, and trying again didn't help. They are the only regular visitor of the database, so this is how we hear that it is gone.

1. Open `/ready` of the API. `DB_UNAVAILABLE`: Neon → project → Usage. When the 100 free hours are used up, it comes back next month or with a paid plan.
2. `ok`: look for `job_failed` in the list of errors. If all have the same `exception.type`, start with the last deploy.

## EventsWaiting

**Today.** The oldest event waits for over 15 minutes. Emails, refunds and the search index are late.

1. `worker_failed` in the list of errors: the worker stands still. Its error says why. A restart in Railway starts it again.
2. No such line: one event fails again and again. Look for `event_failed` with its `event_type`, then [dead events](incidents.md#dead-events-and-emails).

## WebsiteBreaks

**Today.** More than 5 errors in visitors' browsers within half an hour.

1. In the list of errors, open `website_error`: `page`, `name` and `place`. Do they all have the newest `version`? Then roll the website back in Cloudflare → Deployments.
2. `MissingCode`: browsers can't download a page's code. Around a deploy a few are normal. Many mean that the build is incomplete: deploy again.
3. Otherwise follow `caused_by` to the API's answer before it ([how](monitoring.md#finding-the-cause-of-an-error)). A page often breaks on an answer it didn't expect.
4. A flood of made-up reports is possible, because anybody can send them. They only make noise: 10 a minute from one address and 2,000 a day are the most.

## MeasurementsStopped

**Today.** Grafana got nothing from `/metrics` or from the outside check for 15 minutes. The other alerts can't fire until it does.

1. With [ApiDown](#apidown): that is the reason.
2. Alone: Grafana → Connections → Metrics Endpoint → the scrape job says what it got. `401`: `METRICS_TOKEN` was changed in Railway. Enter the new one.
3. The outside check: Testing & synthetics → Checks. Are the free runs used up, or was a check renamed? The names have to be `api-health` and `website`.
