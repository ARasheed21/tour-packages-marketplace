# 18. Observability: OpenTelemetry and Grafana Cloud, without personal data

**Decision.** Grafana Cloud's free plan reads `/metrics` every minute and gets traces, warnings and errors over
OpenTelemetry (OTLP). It also asks for the site from three places in the world. Alerts watch what visitors notice,
and live as tested files in [infra/grafana](../../infra/grafana). A visitor's browser reports a crash to our own API.

**Why.** Nobody told us when the site was down, and a slow request could only be guessed about. One id now
leads from an error to its request, its database queries and its log lines. The standard keeps the choice of receiver
open: another one is two settings, not another library in every file. Grafana reads the measurements, instead of us
sending them, because the page and its token were there already.

**What leaves the server is a list of what may, not of what may not.**

- Spans carry the route's pattern, the operation and table of a query, the name of a service, our request id and the
  type of an error. SQL, values, addresses and messages of errors never go in. FastAPI's own telemetry is off, because it
  sends both.
- A warning or an error is sent with the fields named in `core/logging.py`, and only if the value is one word.
  Its traceback goes without the messages. All of it is still in Railway's log, where only we can read it.
- A browser sends the kind of error, the page's pattern, the version, the place in our code, and the id of the last
  answer. The API refuses anything else.

**Consequences.**

- With the two settings missing, nothing is sent. With the receiver down, batches are dropped and requests go on.
- Reading `/metrics` keeps the server awake, so it is turned on together with that choice. It asks the database
  nothing, so Neon still sleeps.
- One reading reaches one copy of the API. Before there are two copies, the measurements have to be sent instead.
- A visitor's `traceparent` header is ignored: with it anybody could write into our traces, or keep their request out.
- Every request is traced. At our size that is far from the free 50 GB a month; with a hundred times the visitors,
  keep a part of them.
- Prometheus' counters start at 0 with each deploy. The rules use `increase()`, which knows that, and counters that an
  alert reads exist from the start, because the first count of a new series is otherwise missed.
- Alerts are written in Prometheus' format and imported, so `promtool` can prove in CI when each one fires.

**Where this differs from [the design](../superpowers/specs/2026-12-29-observability-design.md).** Nothing asks `/ready`
from outside. Grafana's checks can't be timed to come just after the scheduled jobs, so they would wake the database
once more each time. The jobs need the database anyway, and report when they can't reach it. And the site counts as
down when two places fail at the same time, not twice each. With a check every 2 minutes a second failure takes the
alert past the 5 minutes we promise. In a try it came 4 minutes and 12 seconds after the server was stopped.

**What it costs the server,** measured with a full load on a test machine: 97 instead of 120 tour lists a second with
traces on, which is about 2 ms of work for each, and 5 MB of memory. We are far from that load.
