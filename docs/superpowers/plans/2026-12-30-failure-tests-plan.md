# Failure Tests Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task by task. If the plugin is not in the session, clone https://github.com/obra/superpowers and read the SKILL.md files.

**Goal:** One passing test for each failure in the design, the 17-second case fixed, and a measured recovery time.

**Architecture:** `infra/failures` holds a compose file, one stand-in for all outside services (`outside.py`) and pytest files. `lab.py` starts, breaks and checks. The tests talk to the API only over HTTP, as a visitor does, and read the database and the stand-in's record to check the rules.

**Tech stack:** Docker Compose, Toxiproxy, pytest and httpx from the backend's own environment.

**Spec:** [failure tests design](../specs/2026-12-30-failure-tests-design.md)

## Global constraints

- Never the live site. The lab has no setting for an address.
- The API image isn't changed for a test. Only settings that live has too.
- Request limit 15 s, `/ready` 2 s, normal again within 30 s.
- A test that finds a weakness goes red first. The fix follows, with a fast test in `backend/tests` where one is possible.
- The repository is public: a weakness that isn't fixed stays out of it.

## Review focus

1. A test that passes although nothing was broken: each one proves that the fault was really there.
2. The database freezes while a request with an Idempotency-Key is being cleaned up: the answer still comes within the limit.
3. The visitor tries again while the first try is still being saved: one booking.
4. The API is killed twice in a row at the same place: still once.
5. The restore drill never sends an email, a refund or a payment, and prints nothing personal.

## Tasks

### 1. The lab

Files: create `infra/failures/{compose.yml,outside.py,fill.py,lab.py,conftest.py,rules.sql}`.

- `lab.py`: `Lab.start()`, `Lab.stop()`, `lab.way(name)` with `slow(ms)`, `freeze()`, `cut()`, `mend()`; `lab.sql(query)`; `lab.kill()`, `lab.start_api()`; `lab.later(hours)`; `lab.check()`.
- `outside.py`: Paymob (orders, transactions, refunds, signed messages), Gmail script and Mailjet, AI, exchange rate, S3. `/lab/...` reads the record and sets what happens next.
- [ ] A traveler books, the provider accepts, the traveler pays, a refund goes back, emails go out, a photo is uploaded; all rules hold.

### 2. Database

- [ ] `test_database.py`: slow, frozen, gone, and lost while saving (before and after the commit took effect).
- [ ] Fix the limits that don't hold.

### 3. Payments

- [ ] `test_payments.py`: silent at the start, message twice, late and never, answer to a refund lost.

### 4. Email, AI, storage

- [ ] `test_services.py`.

### 5. Killed

- [ ] `test_killed.py`: in a booking, an event, an email, a refund.

### 6. Timed restore

Files: create `infra/backup/drill.sh`, `infra/backup/private-repository/drill.yml`; modify `docs/runbooks/backups.md`, `.github/workflows/ci.yml`.

- [ ] CI runs the drill on a copy with sample data.
- [ ] One run in the private repository on the newest real copy gives the time for the runbook.

### 7. Workflow, documents

Files: create `.github/workflows/failures.yml`, `docs/runbooks/failure-tests.md`, `docs/adr/0020-failure-tests.md`.

### 8. Review

- [ ] Whole suite, lint, types.
- [ ] A fresh reviewer with the diff, this plan and the review focus. Fix Critical and Important findings, each starting with a failing test.
