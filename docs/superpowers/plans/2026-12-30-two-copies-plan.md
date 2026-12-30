# Two Copies Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task by task. If the plugin is not in the session, clone https://github.com/obra/superpowers and read the SKILL.md files.

**Goal:** Two copies of the API keep every rule that one copy keeps, also when one is killed, and only settings change to get there.

**Architecture:** `RateLimiter` sends the policies marked `shared` to its store and counts the rest in memory. `PostgresStore` counts several of them in one statement, over a small pool of its own. The failed sign-ins and refusals use the same store. The labs of phases 2 and 3 get a second copy behind nginx.

**Tech stack:** Postgres, SQLAlchemy with asyncpg, `limits`, nginx, pytest, k6.

**Spec:** [two copies design](../specs/2026-12-30-two-copies-design.md)

## Global constraints

- Never the live site. No setting in the labs for another address.
- `RATE_LIMIT_STORE=memory` stays the default, and live behaves as before.
- No migration: `rate_limit_counters` is there since 0018.
- The repository is public: a weakness that isn't fixed stays out of it.

## Review focus

1. One address, many requests for somebody else's email: the email's own limit isn't used up.
2. A very long or odd "email": still counted.
3. Fifteen bookings at the same moment: no connection waits for another.
4. The database freezes: sign-in answers within the limit, and is still limited.
5. A copy dies between claiming the pause and sending the alert email: the next hour is silent, not forever.

## Tasks

### 1. Shared counts

Files: `backend/app/gateway/ratelimit.py`, `app/rate_policies.py`, `app/integrations/gateway.py`, `app/core/db.py`, `app/main.py`; tests `tests/unit/gateway/test_ratelimit.py`, `tests/integration/test_gateway_limits.py`.

- `RatePolicy.shared: bool = False`
- `Count = tuple[RateLimitItem, str, Algorithm]`; `RateStore.hit_all(counts: Sequence[Count]) -> list[Window]`: in order, ends with the first that is refused. `RateStore.add(key: str, seconds: int) -> int` and `count(key: str, seconds: int) -> int` for plain counts.
- `RateLimiter.hit_all(*uses: tuple[RatePolicy, tuple[str, ...]], request=None)`; `hit` and `rate_limit(...)` use it.
- `PostgresStore(sessions, *, secret: bytes = b"", patience: float = 2.0)`; `counts_sessions(settings)` makes the small pool.
- [ ] Tests: one trip for several policies; the later ones aren't counted after a refusal; the same limit through two stores; the key isn't readable; a 1 MB key counts; a broken store counts in memory.

### 2. Failed sign-ins and refusals

Files: `app/gateway/{human,protect,install}.py`, `app/modules/auth/router.py`; tests `test_human.py`, `test_protect.py`, `test_gateway_limits.py`.

- `RecentFailures(counts: Counts, threshold=3, window=900)`, `async add`, `async suspicious`; `note_failure` becomes async. `AutoBlocker(blocks, counts, threshold, seconds)` blocks at every `threshold`-th refusal.
- [ ] Two gateways on one store see each other's failures, and block once.

### 3. Pause between alerts

Files: create `app/core/pauses.py`; modify `app/core/alerts.py`; test `tests/integration/test_pauses.py`.

- `async claim(sessions, name, seconds) -> bool`, `async set_pause(sessions, name, seconds) -> None`
- [ ] Two `ErrorAlerts` on one database send one email; a failed one is tried again after 5 minutes; without the database each sends its own.

### 4. Migrations at the same time

Files: `backend/migrations/env.py`; test `tests/integration/test_migrations.py` or its neighbour.

- [ ] Two at once on an empty database both succeed.

### 5. The failure lab with two copies

Files: create `infra/failures/{two.yml,balancer.conf,test_two_copies.py}`; modify `lab.py`, `.github/workflows/failures.yml`.

- `LAB_COPIES=2`: `lab.kill(copy)`, `lab.copies` (one client each), `lab.http` through the balancer.
- [ ] Every row of the spec's table; all of phase 3 with two copies.

### 6. The load lab with two copies

Files: modify `infra/load/{compose.yml,lab.py,report.py}`.

- [ ] `lab.py copies`: one copy and two in turn, three times; the cost of a shared count.

### 7. Documents

- [ ] ADR 21, runbook "A second copy", the threat model's gap, `deploy.md`.
