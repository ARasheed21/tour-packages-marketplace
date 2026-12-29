# Monitoring

Grafana Cloud watches the site: [why and what it may know](../adr/0018-observability.md). When it sends an email, go to [alerts](alerts.md).

## Finding the cause of an error

Start with any id: the `X-Request-ID` header, the `request_id` in an error, or the one in an email.

1. **Grafana → Dashboards → Tour packages.** The list at the bottom has the latest warnings and errors. Open one: it has the type of the error, the place in the code, and a `trace_id`.
2. **The steps:** Grafana → Explore → the traces source → TraceQL, `{ span.request_id = "req_…" }`. Each bar is a step: a database query, a call to another service. The longest bar is where the time went. Work that happened later is a trace of its own: `{ span.request_id = "req_…" && name =~ "event.*" }`.
3. **The whole story:** Railway → the service → Observability, search for the same id. Only there are the messages of the errors. Railway's Free plan keeps them for 3 days.

An error in somebody's browser is the line `website_error`. Its `caused_by` is the last answer of the API before it: use that id for steps 2 and 3. `place` is the file, line and column in the built code, and `version` the commit.

Background work has no request. Its lines have a `run_id`, and `caused_by` when an event is handled: the request that caused the event.

## Setting it up

Secrets go directly into Railway, Grafana and GitHub. Never paste one into a chat or a file.

**Now: traces and errors.** They are only sent when something happens, so the server can still sleep.

1. Make an account at [grafana.com](https://grafana.com/auth/sign-up/create-user), plan **Free**. No card. For the region choose Germany (Frankfurt), close to our server.
2. On your stack's page at grafana.com, the **OpenTelemetry** tile → **Configure** → generate a token. It shows two lines. Copy their values, without quotes, to Railway → Variables:
   - `OTEL_EXPORTER_OTLP_ENDPOINT`
   - `OTEL_EXPORTER_OTLP_HEADERS`, which starts with `Authorization=Basic`
3. After the deploy open a few tours. Within a minute Grafana → Explore → traces shows them.

**Together with [staying awake](deploy.md#staying-awake): everything else.** Reading the measurements and asking from outside keep the server awake. Do the steps in this order: alerts without measurements report at once that nothing is measured.

4. Grafana → Alerting → **Contact points** → the default one: your email address. Press **Test**, and look for the email.
5. Grafana → Connections → **Metrics Endpoint** → add a scrape job: name `tour-packages`, address `https://tour-packages-marketplace-production.up.railway.app/metrics`, type **Bearer**, the value of `METRICS_TOKEN` in Railway, every minute. Use this token and not an API key: checking a key asks the database, and it could never sleep again.
6. Grafana → Testing & synthetics → **Synthetics** → two HTTP checks from Frankfurt, London and Mumbai (or three others). The job names have to be these, because the alerts look for them:

| Job name | Address | Every |
| --- | --- | --- |
| `api-health` | `https://tour-packages-marketplace-production.up.railway.app/health` | 2 minutes |
| `website` | `https://tour-packages.ara4eed21.workers.dev/` | 10 minutes |

That is about 78,000 of the free 100,000 runs a month. Don't use Synthetics' own alerts: ours are enough.

7. Grafana → Administration → Users and access → **Service accounts**: a new one, role **Editor**, then add a token.
8. GitHub → the repository → Settings → Secrets and variables → Actions: `GRAFANA_URL` (`https://<your name>.grafana.net`) and `GRAFANA_TOKEN`. Then Actions → **Grafana** → Run workflow. From then on every change to `infra/grafana` goes there by itself.
9. Look at the dashboard. After a few minutes it has numbers.

## Changing an alert or the dashboard

Change the files in [infra/grafana](../../infra/grafana). What is changed in Grafana itself is replaced by the next upload. `promtool test rules infra/grafana/alerts.test.yml` shows when each alert fires; CI runs it too. To try a dashboard, change it in Grafana, then **Export → JSON** into the file.

## What it costs

Nothing: without a card, Grafana stops taking data at a limit, and the site goes on. The Free plan keeps 14 days, with 10,000 series, 50 GB of traces and 50 GB of logs a month. We use 1,000 to 4,000 series, depending on how many different pages of the API are used. See Grafana → Administration → Cost management.

To stop sending, remove the two settings in Railway.
