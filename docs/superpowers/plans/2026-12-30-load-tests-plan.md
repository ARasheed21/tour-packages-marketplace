# Load Tests Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task by task. If the plugin is not in the session, clone https://github.com/obra/superpowers and read the SKILL.md files.

**Goal:** Know which load the API can take, why not more, and what one fix gained.

**Architecture:** `infra/load` holds the lab as a compose file, the k6 tests and one Python program (`lab.py`, standard library only) that builds, fills, runs, checks and reports. k6 writes one line per request; everything else is worked out from those lines, so there is one source of truth.

**Tech stack:** Docker Compose, k6, Toxiproxy, py-spy, Python's standard library.

**Spec:** [load tests design](../specs/2026-12-30-load-tests-design.md)

## Global constraints

- Never the live site. `lab.py` has no setting for an address.
- The API image isn't changed for the test. Only settings that live has too, or that point to a stand-in.
- 1 CPU and 0.5 GB for the API, without swap.
- Medians of three; a difference under 10% is reported as "no difference".
- The repository is public: a weakness found on the way stays out of it until fixed.

## Review focus

1. k6 can't keep up: the result must say "not valid", not "the API is slow".
2. The API dies or is killed for memory in the middle: a failed run, not a fast one with few requests.
3. Rate limits or the block list answer instead of the app: 429 and 403 count as failed tests.
4. The database is not the same for old and new code: both start from the same filled copy.
5. The fix returns something else than before: the same questions to both versions give the same answers.

## Tasks

### 1. The lab

Files: create `infra/load/compose.yml`, `data.sql`, `people.py`, `outside.py`, `rules.sql`.

- `data.sql` fills a migrated database, sizes as psql variables. `people.py` runs in the API image and writes `target.json`: tokens, tours, dates, slugs.
- `outside.py`: the AI's two models with their usual delay, and a receiver for traces. TLS with a certificate made at the start, so the API calls its real addresses.
- `rules.sql` returns one row for each broken rule.
- [ ] The lab starts, `/ready` answers, `/ready` minus `/health` is within 20% of live.

### 2. The tests

Files: create `infra/load/k6/tests.js`.

- [ ] Every request of the mix answers as expected with one visitor.

### 3. The program

Files: create `infra/load/lab.py`, `infra/load/results.py`; test `backend/tests/unit/test_load_results.py`.

Produces in `results.py`, pure functions over `Request(at, seconds, status, kind)`:
- `percentile(values, p) -> float` (nearest rank), `per_step(requests, steps) -> list[Step]`, `limit_of(steps) -> int` (the highest rate that meets the targets, with all rates before it), `recovery(requests, end_of_peak) -> float | None`, `growth(samples) -> float`, `median_of(runs)`, `compare(old, new) -> "faster" | "slower" | "no difference"`.
- [ ] Tests first: an empty run, one request, a step where everything was refused, a run that ended early, a rate that fails between two that pass, memory that falls.

### 4. Measure, profile, fix the largest

- [ ] `steps` three times on `main`; a py-spy profile at 80% of the limit.
- [ ] A test that fails for the bottleneck, if it can be told without a clock (queries, calls). The fix. The same questions to both versions give the same answers.
- [ ] Old and new code in turn, three times.

### 5. Workflow, documents

Files: create `.github/workflows/load.yml`, `docs/runbooks/load-tests.md`, `docs/adr/0019-load-tests.md`.

- [ ] Weekly short run; the full comparison for `load/**` branches and by hand.
- [ ] The runbook: how to run it, how to read it, the limit and what to do when we get near it.

### 6. Review

- [ ] Whole suite, lint, types.
- [ ] A fresh reviewer with the diff, this plan and the review focus. Fix Critical and Important findings, each starting with a failing test.
