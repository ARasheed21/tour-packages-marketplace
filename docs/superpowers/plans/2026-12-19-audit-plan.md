# Audit Log Service Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the existing `audit_events` log into a reusable audit service: a contract, a module boundary, one shape for changes, an append-only table, retention and privacy scrubbing, and (A2) a hash chain with a verify endpoint. Existing data migrates in place, and the admin Audit log page keeps working.

**Architecture:** Call sites build an `AuditEntry` (from `app/contracts/audit.py`) and call `audit.record(session, entry)` in the same transaction as the change. `app/modules/audit` imports only `app.core` and `app.contracts`, and gets actor names through an `ActorDirectory` port implemented in `app/integrations/audit.py`. A trigger makes the table append-only, except inside a transaction that set `audit.maintenance = on` (retention, sealing, test cleanup). Retention and sealing run as jobs in the existing 2-hourly tick.

**Tech stack:** As before. No new backend or frontend dependency.

**Spec:** `docs/superpowers/specs/2026-12-19-audit-service-design.md` (cited as A§n).

## Global Constraints

- All earlier Global Constraints still apply (layers, error envelope, `RequestModel`, keyset pagination, UTC, lock order, no personal data in logs).
- An audit entry is written **before the commit, in the same transaction** as its change. Never after the commit, never in a background task.
- `app/modules/audit/**` imports only `app.core.*`, `app.contracts.*` and itself. `app/contracts/audit.py` imports only stdlib and pydantic. Enforced from Task A1.1.
- No text typed by a traveler or provider in `changes`, `metadata` or `note`. `note` is only allowed on actions in `ADMIN_NOTE_ACTIONS`. Email and phone are always redacted in diffs.
- Nothing may UPDATE, DELETE or TRUNCATE `audit_events` without `SET LOCAL audit.maintenance = 'on'`, and only `audit/retention.py`, `audit/seal.py` and `tests/conftest.py` may set it (a grep test enforces this in Task A1.3).
- Retention: at most 1000 rows per step per tick. Seal: at most 2000 rows per tick. Verify: at most 5000 rows or 10 s per call.
- New settings: `AUDIT_SOURCE` = `tour-marketplace`, `AUDIT_IP_RETENTION_DAYS` = 90, `AUDIT_SESSION_RETENTION_DAYS` = 90, `AUDIT_RETENTION_DAYS` = 730. They are not secret and need no Railway change, because the defaults are the production values.
- One PR per phase (A1, A2), branch `feat/audit-aN`, CI green, Claude merges, then **stop for Ahmed to test**.
- Every route change: `scripts/access_matrix.py`, `docs/openapi.json` (`scripts/export_openapi.py`), `docs/authorization-matrix.md` and `docs/error-catalog.md` (`scripts/export_docs.py`), and `frontend/src/api/schema.d.ts` regenerated.
- Work runs on Ahmed's PC through Remote Control (`C:\Ahmed\Projects\Tour Packages Marketplace`, local Postgres 17 on port 5433). C: is nearly full: no new caches or installs, and clean `.pytest_cache` and build output when done.

## Review Focus

1. **The migration backfill on production data** (Task A1.2): every old metadata shape ends up in `changes`/`reason`/`note`, nothing is lost, and downgrade restores it. Run it against a copy of the data on local Postgres before merging.
2. **The trigger with existing code paths** (Task A1.3): no current code updates or deletes audit rows, except `migrations/versions/0006` downgrade (it runs before 0011's trigger exists, so it's fine) and test cleanup.
3. **A business action rolls back after `record()`**: no row. Existing tests cover the bookings path, and A1.4 adds one for the shim-free writer.
4. **Seal vs. concurrent inserts** (A2): a row whose transaction commits late with a lower `seq` must not be skipped forever. The 5-minute lag plus "seal in `seq` order, stop at the first gap younger than 1 hour" handles it. A test inserts out of order.
5. **Retention vs. the chain** (A2): deleting sealed rows moves the anchor, and verify from the anchor still passes.

---

## File Structure

```text
backend/app/contracts/audit.py                NEW  AuditEntry, ActorType, REDACTED, ADMIN_NOTE_ACTIONS, diff()
backend/app/core/audit_context.py             NEW  context var + middleware: ip, user agent
backend/app/modules/audit/
    models.py        CHANGED  new columns; seq/hash in A2
    service.py       CHANGED  record(); record_audit() shim (removed at the end of A1)
    ports.py         NEW      ActorDirectory protocol
    repository.py    CHANGED  no User import; actor_type filter
    schemas.py       CHANGED  new fields
    router.py        CHANGED  actor_type filter; A2 /verify
    retention.py     NEW      purge()
    seal.py          NEW (A2) seal(), verify(), canonical_json()
backend/app/integrations/audit.py             NEW  UserActorDirectory
backend/app/main.py                           CHANGED  middleware, app.state.audit_actors, notification_audit -> record
backend/app/modules/jobs/router.py            CHANGED  Job("audit_retention"), A2 Job("audit_seal"), audit_head in response
backend/app/modules/notifications/ports.py    CHANGED  AuditRecorder takes AuditEntry
backend/migrations/versions/0011_audit_service.py   NEW
backend/migrations/versions/0012_audit_seal.py      NEW (A2)
backend/tests/contract/test_boundaries.py     CHANGED  + audit module
backend/tests/unit/test_audit_contract.py     NEW
backend/tests/integration/test_audit*.py      CHANGED/NEW
docs/audit/README.md, docs/audit/schema.sql   NEW  reuse kit (A§11)
docs/events/AuditEntry.schema.json            NEW  (export script)
frontend/src/features/admin/audit/*           CHANGED  changes renderer, system filter, A2 integrity button
```

---

## Phase A1: audit service core (PR `feat/audit-a1`)

### Task A1.1: contract and boundary

**Files:** `app/contracts/audit.py`, `tests/unit/test_audit_contract.py`, `tests/contract/test_boundaries.py`, `scripts/export_events.py` (or whatever writes `docs/events/`).

- [x] Write failing unit tests: action regex (`^[a-z_]+\.[a-z_]+$`, 3–80 chars); `actor_id=None` forces `actor_type="system"`, and `actor_type="user"` with `actor_id=None` is refused; `reason` regex `^[a-z_]{1,40}$`; `note` ≤ 500 chars and refused unless the action is in `ADMIN_NOTE_ACTIONS`; `metadata` only flat JSON scalars or lists of them.
- [x] Test `diff()`: unchanged fields are left out; enum → `.value`; `date`/`datetime` → ISO; `Decimal`/`UUID` → `str`; redacted field → `[REDACTED, REDACTED]`; field only in `after` → `[None, new]`.
- [x] Implement (A§6). `ADMIN_NOTE_ACTIONS = frozenset({"user.suspended", "provider.rejected", "provider.suspended", "tour.rejected", "tour.hidden", "review.hidden"})`. Check the real action list in `tours/workflow.py:_AUDIT_ACTIONS` and match it exactly.
- [x] Extend the boundary test: `app/modules/audit` may import only `app.core`, `app.contracts` and itself. It fails now (`repository.py` imports `User`). Mark it `xfail(strict=True)` until A1.5.
- [x] Add `AuditEntry` to the events JSON Schema export, and regenerate `docs/events/`.
- [x] Commit: `feat(audit): audit entry contract and diff helper`.

### Task A1.2: migration 0011 with backfill

**Files:** `migrations/versions/0011_audit_service.py`, `app/modules/audit/models.py`, `tests/integration/test_migrate.py`.

- [x] Write the migration test first: downgrade to 0010, insert one row of each old shape (catalog `changes`, settings `changes` with `entity_id` NULL, status `from/to`, `from/to` + code `reason`, `from/to` + typed `reason`, provider profile `fields` + `business_name`, system actor with `actor_id` NULL, plain `metadata` such as `audience`), upgrade, assert the new columns, downgrade, assert the original JSON comes back.
- [x] Columns (A§7): `actor_type` text NOT NULL default 'user' + CHECK; `changes` JSONB; `reason` text; `note` text; `source` text NOT NULL default 'tour-marketplace'; `user_agent` varchar(200). Indexes `ix_audit_events_action_created` (action, created_at) and partial `ix_audit_events_ip_created` on created_at `WHERE ip_address IS NOT NULL`.
- [x] Backfill as five `op.execute` statements, in A§7 order. Known codes are a literal list in the migration (copied from `describe.ts` REASONS, plus `no_answer`, `provider_suspended`, `traveler_suspended`, `provider_unavailable`), never imported from app code. Example for status:

```sql
UPDATE audit_events
SET changes = COALESCE(changes, '{}'::jsonb)
              || jsonb_build_object('status', jsonb_build_array(metadata->'from', metadata->'to')),
    metadata = metadata - 'from' - 'to'
WHERE metadata ? 'from' AND metadata ? 'to';
```

- [x] Provider profile: `changes = {business_name: [from, to]}` plus every other name in `metadata.fields` as `["[hidden]","[hidden]"]`; then remove `fields` and `business_name`. Downgrade rebuilds `fields` as the sorted keys of `changes`.
- [x] Create the trigger function and both triggers (A§7) at the end of upgrade. Downgrade drops them first.
- [x] Update `AuditEvent` to the new columns.
- [x] Run against a dump of production `audit_events` on local Postgres (5433). Ahmed exports it with `pg_dump --data-only -t audit_events`, or the RC session does it with the Neon URL he provides. Check `SELECT count(*) ... WHERE metadata ? 'from' OR metadata ? 'reason' OR metadata ? 'changes'` is 0 after upgrade.
- [x] Commit: `feat(audit): migrate audit_events to one change shape, append-only trigger`.

### Task A1.3: append-only guard in tests and code

- [x] `tests/conftest.py:delete_everything`: `SET LOCAL audit.maintenance = 'on'` in the same transaction before `delete(AuditEvent)`.
- [x] Integration tests: UPDATE, DELETE and TRUNCATE each raise `insufficient_privilege` (SQLSTATE 42501) without maintenance, and work with it on in that transaction only (the next transaction is guarded again).
- [x] Grep test: only `audit/retention.py`, `audit/seal.py` and `tests/conftest.py` contain `audit.maintenance`.
- [x] Commit: `test(audit): append-only guard`.

### Task A1.4: writer and context

**Files:** `app/core/audit_context.py`, `app/modules/audit/service.py`, `app/main.py`.

- [x] Middleware sets `audit_context_ctx` = `(ip, user_agent[:200])` from the request. Register it next to the request-id middleware.
- [x] `record(session, entry) -> AuditEvent`: maps the entry to a row, adds `ip_address`, `user_agent`, `request_id`, `source` = `settings.AUDIT_SOURCE`, then `session.add`, `flush`. Size guard (A§8.1): serialised entry over 8 KB raises `ValueError` when `settings.ENV != "production"`. In production it logs `audit_entry_too_large` (action and size only) and stores `changes` as `{field: [REDACTED, REDACTED]}`.
- [x] `record_audit(...)` shim: same signature as today, converts `metadata.from/to`/`changes`/`reason` to an `AuditEntry` and calls `record()`. It ignores `request` (context comes from the middleware).
- [x] Tests: row written with context inside a request (use the test client); a system entry outside a request has NULL ip and user agent; rollback leaves no row; oversized entry raises in tests.
- [x] Commit: `feat(audit): record() writer with request context`.

### Task A1.5: switch call sites, add new actions, cut the boundary

One commit per module. The tests for that module must pass after each one.

- [x] auth (`_audit`), users/admin (suspend/reactivate: `changes.status`, `note` = typed reason), providers (3 sites: status, profile diff with `redact` = all fields except `business_name`), tours/workflow + moderation (`changes.status`, `changes.featured`, `note` for reject/hide), bookings/workflow (2 sites) + service (`changes.status`, `reason` code, `metadata.travelers`), reviews, catalog (use `diff()`), settings (use `diff()`), announcements, events_admin.
- [x] Notifications: `ports.AuditRecorder` becomes `async (session, entry: AuditEntry) -> object`; `admin.py` builds entries; `main.py` sets `app.state.notification_audit = record`.
- [x] New: `user.registered` in `auth/service.register` (actor = new user, `metadata.role`); `user.profile_updated` in `users/service.update_me` with `diff(redact={"email", "phone"})`, written only when something changed. Check the real field names on `UpdateMeRequest`.
- [x] `ports.ActorDirectory` (`async names(session, ids) -> dict[UUID, tuple[str, str | None]]`), `integrations/audit.UserActorDirectory` (the query moved from `repository.actors`), `app.state.audit_actors`, used by the router through a dependency. Remove the `User` import from `repository.py`. Remove `xfail` from the boundary test.
- [x] Delete the `record_audit` shim. `grep -r record_audit backend/` is empty.
- [x] Commit per module: `refactor(<module>): record audit entries through the contract`.

### Task A1.6: read API and retention

- [x] `AuditEventOut` gains `actor_type`, `changes`, `reason`, `note`, `source`. `metadata` stays. The router gains the `actor_type` filter. Tests in `test_audit_log.py` for the new fields and filter, and for an admin seeing `note`.
- [x] `audit/retention.py:purge(sessions, now) -> dict[str, int]` (A§8.4): one transaction, `SET LOCAL audit.maintenance = 'on'`, three steps with `LIMIT 1000` through `ctid IN (SELECT ctid ... LIMIT 1000)`. It returns `{"audit_ip_wiped", "audit_sessions_deleted", "audit_deleted"}`.
- [x] Register `Job("audit_retention", ...)` last in `jobs/router.py:tick_jobs`. Test: rows on both sides of each boundary, batch limit respected, counts in the tick response.
- [x] Settings in `core/config.py`, `.env.example` and `docs/runbooks/deploy.md` (defaults are the production values, so nothing to set in Railway).
- [x] Regenerate OpenAPI, the access matrix docs, the error catalog and `schema.d.ts`.
- [x] Commit: `feat(audit): new fields in the admin API, retention job`.

### Task A1.7: website

- [x] `describe.ts`: one `describeChanges(changes)` → lines such as "status: pending → accepted", where `[hidden]` reads "changed". Remove the per-action metadata readers that the backfill made obsolete. Add labels for `user.registered`, `user.profile_updated`. Show `note` as "Reason (admins only)".
- [x] Audit log page: "Done by" filter (anyone / people / the system), mapped to `actor_type`.
- [x] `AuditLog.test.tsx`: changes renderer, a hidden field, the system filter, a note.
- [x] Commit: `feat(web): audit log reads one change shape`.

### Task A1.8: reuse kit and docs

- [x] `docs/audit/README.md` (A§11 checklist, naming rule, privacy rules, retention table, outbox extraction path from A§9).
- [x] `docs/audit/schema.sql`: the final table, indexes and trigger, for a fresh project (made from `pg_dump --schema-only -t audit_events` on local Postgres after the migration).
- [x] `docs/threat-model.md` audit section: trigger, retention, `note` rule.
- [x] Copy the spec and this plan into `docs/superpowers/{specs,plans}/` if they aren't there yet.
- [ ] Commit, open PR `feat/audit-a1`, CI green, merge, check the live `/docs` and the admin Audit log page on production. **Stop for Ahmed to test.**

**Definition of done, A1** (every item true, or A1 isn't done):

1. Every A1 task box is checked.
2. CI is green on the PR: backend tests, lint, type check, contract tests (OpenAPI, events, boundaries), frontend tests and build.
3. The boundary test passes with no `xfail`, and `grep -r record_audit backend/` is empty.
4. Migration 0011 has been run up and down on a copy of the production `audit_events` data, with zero rows left in an old shape (`metadata` holding `from`, `to`, `reason`, `changes`, `fields` or `business_name`).
5. Tests prove UPDATE, DELETE and TRUNCATE are refused without `audit.maintenance`.
6. OpenAPI, the authorization matrix, the error catalog, `schema.d.ts`, `docs/events/`, `docs/audit/` and the threat model are updated in the same PR.
7. The PR is merged, Railway has deployed it, and `/ready` is OK.
8. Checked on production: old entries show as "status: x → y" on the Audit log page, and the next Jobs run shows the `audit_*` counts.
9. Ahmed has run his test list below and said go.

**What Ahmed tests after A1:** the Audit log page on production shows old entries with "status: x → y" lines, and suspension reasons show as notes. A new sign-up shows `user.registered`. Changing his own name shows `user.profile_updated` and the phone shows as "changed". The "Done by: the system" filter shows expired bookings. The next tick's output in GitHub Actions lists the three `audit_*` counts.

---

## Phase A2: tamper evidence (PR `feat/audit-a2`)

### Task A2.1: migration 0012 and canonical form

- [x] `seq BIGINT GENERATED ALWAYS AS IDENTITY` (existing rows get numbers in `created_at, id` order: add it as a plain column, fill it with `row_number()`, then attach the identity with `START WITH max+1`), unique index on `seq`, `hash BYTEA NULL`, table `audit_chain` with one row (id = 1, nothing sealed yet).
- [x] `seal.canonical_json(row) -> bytes`: `json.dumps` with `sort_keys=True`, `separators=(",", ":")`, `ensure_ascii=False`, over `seq, id, created_at (ISO, UTC, microseconds), actor_id, actor_type, action, entity_type, entity_id, changes, reason, note, metadata, request_id, source`. Leave out `ip_address`, `user_agent`, `hash`. Unit test with a fixed vector that must never change.
- [x] Commit.

### Task A2.2: seal job

- [x] `seal(sessions, now) -> dict`: one transaction, `SELECT ... FROM audit_chain WHERE id = 1 FOR UPDATE`, `SET LOCAL audit.maintenance = 'on'`, then take unsealed rows with `seq > head_seq` and `created_at < now - 5 min`, ordered by `seq`, `LIMIT 2000`. Stop at the first gap in `seq` whose neighbours are younger than 1 hour. An older gap is a rolled-back insert: identity values are never reused, so skip it. For each row: `hash = sha256(prev || canonical_json(row))`, update the row, then update the head. Return `{"audit_sealed": n}` and `audit_head: {seq, hash_hex}`.
- [x] Job `audit_seal` after `audit_retention`. The tick response includes `audit_head`, and `.github/workflows/jobs.yml` prints it in the log.
- [x] Tests: seal 3 rows, then 2 more continue the chain; two concurrent seals produce one chain (second waits on the lock, seals nothing new); a gap from a rolled-back transaction older than 1 hour is skipped, a newer one stops sealing.
- [x] Commit.

### Task A2.3: retention with the anchor

- [x] Step 3 of `purge` deletes only sealed rows (`seq <= head_seq`), in `seq` order, and sets `anchor_seq, anchor_hash` to the last deleted chained row's values.
- [x] Step 1 (IP wipe) doesn't touch the hash, because the IP isn't part of it.
- [x] Step 2 (session rows after 90 days) would leave holes in the chain, so session actions (`user.logged_in`, `user.password_reset`) are **kept out of the chain**: seal and verify skip them, and their `hash` stays NULL (A§10).
- [x] Tests: retention then verify passes; anchor moves.
- [x] Commit.

### Task A2.4: verify endpoint and website

- [x] `GET /admin/audit-events/verify?from_seq=` (admin only, rate limited like other admin reads): starts at `max(from_seq, anchor_seq)` with the matching previous hash, checks up to 5000 rows or 10 s, returns `{ok, checked, first_bad_seq, next_from_seq, head_seq}`. Access matrix, OpenAPI, docs.
- [x] Test: tamper with one row's `changes` (maintenance on), verify reports that `seq`. Delete a sealed row in the middle, verify reports the gap.
- [x] Website: a "Check integrity" button on the Audit log page that calls verify until `next_from_seq` is null, with a progress line, then "All N entries check out", or "Entry #seq doesn't match its seal".
- [ ] Commit, PR `feat/audit-a2`, CI green, merge, check on production. **Stop for Ahmed to test.**

As built: the tick's `audit_sealed` count sits with the others, and `audit_head` is a key of the tick's answer next to `jobs`. Retention deletes from the start of the chain only, so an old entry behind a newer one waits. A changed entry is reported at its own `seq`, a removed one at the next `seq`, removed newest ones at the head. Verify is limited to 30 calls a minute per admin (admin reads had no limit to copy).

**Definition of done, A2:**

1. Every A2 task box is checked, and CI is green.
2. Tests prove that tampering with one row is found at the right `seq`, that a deleted middle row is found, that verify still passes after retention moves the anchor, that two seals running at once make one chain, and that the canonical-JSON test vector is unchanged.
3. The PR is merged, Railway has deployed it, and `/ready` is OK.
4. Checked on production: the first tick after the deploy seals the existing history, `audit_head` appears in the Jobs log, and "Check integrity" says every entry checks out.
5. `docs/audit/README.md` explains the chain, the anchor, and why session rows stay out of the chain.
6. Ahmed has run his test list below and said go. The audit service is then complete.

**What Ahmed tests after A2:** "Check integrity" says everything checks out. After the next tick, the GitHub Actions Jobs log shows `audit_head`. Optional: on local Postgres, change one row with maintenance on, and see the check point to it.
