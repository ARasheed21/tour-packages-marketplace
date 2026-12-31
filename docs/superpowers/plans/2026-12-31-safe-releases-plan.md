# Safe Releases Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task by task. If the plugin is not in the session, clone https://github.com/obra/superpowers and read the SKILL.md files.

**Goal:** A merge reaches a staging site first, a button moves the tested commit to live, and going back is practised and timed.

**Architecture:** Two branches (`main` → staging, `live` → live) that the hosts follow by themselves. One short test, `smoke.py`, is used on a pull request, on staging and on live. Three workflows: `contract.yml`, `staging.yml`, `release.yml`.

**Tech stack:** GitHub Actions, Railway environments, Cloudflare Workers environments, Neon, oasdiff, coverage.py.

**Spec:** [safe releases design](../specs/2026-12-31-safe-releases-design.md)

## Global constraints

- Live changes only after Ahmed's go. Until the switch, live follows `main` as before.
- No secret of live on staging, and no key of Railway, Cloudflare or Neon in GitHub.
- `smoke.py --write` never against live.
- The repository is public: a weakness that isn't fixed stays out of it.

## Review focus

1. `SAMPLE_DATA=on` is set on live by mistake: no account is added.
2. Release is started for a commit whose Staging run failed, is still running, or never ran: refused.
3. Release is started for a commit behind live, or on another branch: refused, `live` doesn't move.
4. Staging sleeps or has just started: the short test waits, and doesn't fail at the first `502`.
5. The sample dates have passed, or are full after many tests: there is still something to book.

## Tasks

### 1. Version in `/health`

`backend/app/modules/health/router.py`; test `tests/integration/test_health.py` or where `/health` is tested.
- With `RAILWAY_GIT_COMMIT_SHA`: `{"status": "ok", "version": "<12 characters>"}`; without: `{"status": "ok"}`.

### 2. Sample data when hosted

`backend/scripts/seed.py`, `backend/entrypoint.sh`; tests `tests/integration/test_seed.py`.
- `refuse_reason(environment, database_url, sample_data=False, password=DEFAULT) -> str | None`
- `async somebody_elses(session) -> bool`: people, but no sample provider.
- `async top_up_dates(session, provider_id) -> int`: every published sample tour has open dates in 1, 2, 4 and 8 weeks. Only for the hosted sample.
- Photos go to `create_storage(settings)`.

### 3. The short test

`backend/scripts/smoke.py`; tests `tests/unit/test_smoke.py`, against a real local HTTP server.
- `python scripts/smoke.py SITE [--api URL] [--version SHA] [--wait SECONDS] [--write]`
- Reads: `/health` version, website version, tour list, a tour, its dates, a search, `/ready`.
- Writes: register, sign in, book, see the booking, cancel it.

### 4. Clean stops

`backend/entrypoint.sh`; test: a real uvicorn process gets `SIGTERM` during a slow request, and the request is answered.

### 5. Website of staging

`frontend/wrangler.jsonc` (`env.staging`), `frontend/vite.config.ts` (bucket address, `noindex`, the bar); test with vitest on the functions, and a build.

### 6. Checks on a pull request

`.github/workflows/contract.yml`, `ci.yml` (job `rollback`, coverage), `backend/pyproject.toml`, `frontend/vite.config.ts`.

### 7. Staging and Release workflows

`.github/workflows/staging.yml`, `release.yml`, `infra/release/may_release.sh` with a test.

### 8. Set up staging, try everything on the branch, drills

### 9. Runbooks, ADR 22, review, pull request

### 10. After the go: merge, switch live to `live`, first release
