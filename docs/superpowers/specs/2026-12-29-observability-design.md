# Observability design (reliability phase 1)

Approved by Ahmed on 2026-12-29. Phases 2 to 5 (load tests, failure tests, two copies, safe releases) have their own documents when they start.

**Goal.** Hear about an outage within about 5 minutes, and find the cause of any error from one id.

## What we build

1. **Stay awake.** Railway's sleep is turned off once the service is on the Free plan, and cost and memory are watched for a week. The waiting API asks the database nothing, so Neon can still sleep: its free hours don't last for a whole month awake.
2. **Measurements with history.** Grafana Cloud reads `/metrics` every minute with `METRICS_TOKEN`. New: job results and the time of the last run, calls to outside services by duration, database connections in use, and slower time groups up to 20 seconds. The oldest waiting event is given as the time it was created, so a stuck worker shows.
3. **Traces.** OpenTelemetry follows a request through the API, each database query and each outside call. An event handled in the background is linked to the request that caused it.
4. **Logs in one format.** Lines of the web server and of Python are JSON too. Background lines have a run id. Warnings and errors also go to Grafana.
5. **Website crashes.** The browser reports the error's name, page and version to a small, rate-limited API route.
6. **Outside check.** Grafana calls `/health` every 2 minutes from 3 places and the home page every 10 minutes. The database is checked by the scheduled jobs, which need it anyway.
7. **One dashboard and few alerts**, each with its runbook page.

## Targets, over 14 days

| What visitors notice | Target |
| --- | --- |
| The API answers | 99.5% of requests without a server error |
| Pages are fast | 95% of tour list and tour page requests under 500 ms on the server |
| Work behind the scenes happens | 99% of events handled within 5 minutes; jobs never more than 2 hours late |

They count after two weeks of real data. 99.9% would allow 20 minutes in 14 days on free plans with one copy, and a target nobody can keep teaches everybody to ignore it.

## Alerts

| Alert | When | Urgency |
| --- | --- | --- |
| The site is down | 2 of 3 places fail twice | Now |
| Errors use up the allowance fast | Over 7% fail in the last hour and still in the last 5 minutes, with at least 20 requests | Now |
| Errors use it up slowly | Over 3% fail in 6 hours, with at least 50 requests | Today |
| The jobs stopped | No successful run for 2 hours | Today |
| Work piles up | The oldest waiting event is over 15 minutes old | Today |

7% and 3% are 14 and 6 times the allowed 0.5%, as in [Google's SRE workbook](https://sre.google/workbook/alerting-on-slos/). The minimum number of requests is there because one failure among three visitors is not an outage.

## Choices

- **Grafana reads, the API doesn't send its measurements.** The page and its token exist. It works only with one copy: with two, each reading would reach a random one.
- **OpenTelemetry instead of one company's library.** An open standard, so the receiver can change without touching the code.
- **Alerts on what visitors notice, not on CPU.**
- **Private data stays home.** Traces hold the route's pattern, never the full address, values, emails, names or user ids.
