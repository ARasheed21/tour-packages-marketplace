# Observability Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task by task. If the plugin is not in the session, clone https://github.com/obra/superpowers and read the SKILL.md files.

**Goal:** Hear about an outage within about 5 minutes, and find the cause of any error from one id.

**Architecture:** The gateway package measures and traces requests and outside calls with the OpenTelemetry *API* only, which does nothing until a receiver is set up. `app/core/telemetry.py` sets the receiver up from two settings. Alerts and the dashboard are files in `infra/grafana`, tested in CI and uploaded by a script.

**Tech stack:** as before, plus `opentelemetry-sdk` and `opentelemetry-exporter-otlp-proto-http`; Prometheus' `promtool` in CI.

**Spec:** [observability design](../specs/2026-12-29-observability-design.md)

## Global constraints

- Nothing personal leaves for Grafana: no address, query string, SQL text or value, email, name, user id, IP address or exception message. What is sent is an allow list, not a block list.
- Without the two settings nothing is sent and nothing gets slower. A receiver that is down never slows or fails a request.
- `/health`, `/metrics` and an idle worker never ask the database.
- Labels only take known values. Under 5,000 series in all (the free plan has 10,000).
- `app/gateway` imports nothing from the app.
- No migration. New fields of the event envelope are optional, because two versions run side by side at a deploy.
- After API changes: `export_openapi.py`, `export_docs.py`, `npm run api:types`.

## Review focus

1. The database hangs or the visitor leaves in the middle of a query: the span still ends and nothing leaks into the next request.
2. An error message, SQL text or address with an email in it: none of it reaches the exporter.
3. The receiver is down or refuses the token: requests are as fast as before, and its own warnings are not sent to it in a circle.
4. The process restarts between two readings, or a counter appears for the first time with 1: alerts still count right.
5. Someone floods the crash route or sends made-up names: bounded lines and series, no database work, no email of ours used up.

## Tasks

### 1. Measurements

Files: `gateway/metrics.py`, `gateway/outbound.py`, `core/metrics.py`, `core/jobs.py`, `core/outbox.py`, `core/email.py`, `core/storage.py`, `modules/jobs/router.py`, `main.py`.

Produces:
- `http_request_duration_seconds` with groups up to 15 and 20 s.
- `api_requests_total{result="ok"|"server_error"}`, both there from the start. It leaves out `/health`, `/ready`, `/metrics`, `/internal/*` and unknown addresses, but counts a 5xx given before the route was known (load shedding).
- `outbound_request_duration_seconds{service}`; not for calls the open breaker refused. Emails and the image bucket (`storage`) are counted too.
- `db_connections{state="in_use"|"idle"|"max"}`, read from the pool when somebody looks.
- `job_results_total{job,outcome}` (`ok`, `items_failed`, `failed`, `skipped`), `job_last_duration_seconds{job}`, `tick_runs_total{outcome}` (`ok`, `partial`, `failed` = every job that ran failed), `tick_last_success_timestamp_seconds`.
- `outbox_oldest_pending_timestamp_seconds` (0: none), set by the worker, and by a commit that publishes when nothing was waiting. Replaces `outbox_oldest_pending_seconds`.
- `outbox_event_age_seconds`: from created to handled or given up.
- `app_info{version}`.

- [ ] Tests first for each line above, then the code, then commit.

### 2. Traces

Files: create `gateway/tracing.py`, `core/telemetry.py`; modify `gateway/context.py`, `gateway/outbound.py`, `core/db.py`, `core/outbox.py`, `core/worker.py`, `core/jobs.py`, `contracts/events.py`, `core/config.py`, `main.py`.

Produces:
- `span(name, *, kind, links=(), **attributes)`: never records an exception's message, only its type. `traceparent()`, `link_to(traceparent)`, `trace_id()`.
- A request starts its own trace. A visitor's `traceparent` is not a parent: it would let anybody write into our traces.
- `Settings.otel_exporter_otlp_endpoint` and `otel_exporter_otlp_headers`, the names Grafana shows. Both or neither, https when hosted.
- Query spans are named by operation and table (`SELECT tours`), only inside another span.
- `Envelope.trace_parent: str | None = None`.

- [ ] Tests with the SDK's in-memory exporter, then the code, then commit.

### 3. Logs

Files: `core/logging.py`, `core/telemetry.py`, `core/worker.py`, `modules/bookings/closing.py`, `core/outbox.py`.

Produces: one JSON handler for structlog, Python and uvicorn; `run_id` on background lines and `caused_by` (the request id) on lines while an event is handled; warnings and errors to the receiver with allowed fields only.

- [ ] Tests, code, commit.

### 4. Website crashes

Files: create `modules/website_errors/`, `frontend/src/lib/crash-reports.ts`; modify `RouteError.tsx`, `main.tsx`, `router.tsx`, `api/client.ts`, `vite.config.ts`, `PrivacyPage.tsx`, `integrations/gateway.py`.

Produces: `POST /api/v1/website-errors` → 204, body `{kind, name, page, version, place, request_id}`; one line `website_error` and `website_errors_total{kind}`; 10 a minute per address, 2,000 a day together, 2 KB.

- [ ] Tests, code, generated files, commit.

### 5. Dashboard, alerts, runbook

Files: create `infra/grafana/alerts.yml`, `alerts.test.yml`, `dashboard.json`, `upload.py`, `.github/workflows/grafana.yml`, `docs/runbooks/alerts.md`, `docs/runbooks/monitoring.md`, `docs/adr/0018-observability.md`; modify `ci.yml`, `deploy.md`, `incidents.md`, the threat model.

- [ ] `promtool test rules` proves when each alert fires and when it doesn't.
- [ ] A contract test: every measurement named in the files exists in the app, and every alert's runbook heading exists.
- [ ] Try it all with a real Prometheus and Grafana on this machine: stop the API and time the alert; follow one id from a crash to its trace and log lines.
- [ ] Measure requests per second and memory with and without traces.

### 6. Review

- [ ] Whole suite, lint, types, website tests, journeys.
- [ ] A fresh reviewer with the diff, this plan and the review focus. Fix Critical and Important findings, each starting with a failing test.
