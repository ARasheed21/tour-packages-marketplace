# Audit Log Service — Design

Date: 2026-12-19 · Status: **approved by Ahmed 2026-12-19** (Q1–Q3 defaults accepted) · Repo: `ARasheed21/tour-packages-marketplace` (main at `ec2be6f`)

Approach chosen by Ahmed on 2026-12-19: **grow our own audit module** (not postgresql-audit, not a hybrid).

---

## 1. Intent and why

The marketplace already keeps an audit log. This design turns it into the second **reusable helper service**, after notifications. It should be something we can copy into a hotel, restaurant, event or e-learning project and wire up in an afternoon.

It does two jobs:

1. **For the marketplace:** answer "who did what, to which thing, when, from where, and what exactly changed", for admins, for disputes ("the provider says they never cancelled") and for security ("who suspended this account?").
2. **For Ahmed's portfolio and learning:** a real example of append-only storage, structured change diffs, data retention and privacy scrubbing, module boundaries, and (phase A2) tamper evidence with a hash chain.

### What exists today (`main` at `ec2be6f`)

| Part | Where | What it does |
| --- | --- | --- |
| Table `audit_events` | `app/modules/audit/models.py`, migrations `0003`, `0006` | `id` (uuid7), `actor_id`, `action`, `entity_type`, `entity_id`, `metadata` JSONB, `ip_address` INET, `request_id`, `created_at`. Indexes on actor, (entity_type, entity_id), created_at. |
| Writer `record_audit()` | `app/modules/audit/service.py` | Adds a row **in the caller's transaction** (the caller commits). Takes the IP from the FastAPI `Request` and the request id from the context var. |
| Call sites | 16 places in auth, users, providers, tours, bookings, reviews, catalog, settings, announcements, events_admin, notifications | About 35 action names, from `user.logged_in` to `notification.retried`. Notifications gets the writer injected (`app.state.notification_audit`, port `notifications/ports.py:AuditRecorder`), so it keeps its boundary. |
| Read API | `GET /admin/audit-events` (`audit/router.py`) | Admin only, filters by actor, action, entity type/id and time range, keyset pages, total count. Actor names come from a join to `users`. |
| Website | `frontend/src/features/admin/audit/` | The Audit log page, with links from the user and provider pages ("What this person did", "History"). `describe.ts` turns actions into sentences. |
| Rules | `docs/threat-model.md` §"audit" | Every admin change is logged in the same transaction. The API can't change or delete audit events. Notes and reasons that people type are never copied (they can hold phone numbers). |

What's good: atomic with the change, request id and IP, a working admin page, privacy rules already followed at the call sites.

What's missing:

- **Changes are stored in three different shapes:** `metadata.changes = {field: [old, new]}` (catalog, settings), `metadata.from/to` (status changes) and `metadata.business_name.from/to` (provider rename). The website has to know each one.
- **No boundary.** `audit/repository.py` imports `users.models.User`, so the module can't be lifted into another project as it is.
- **Append-only only by convention.** Nothing stops a bug, or a future endpoint, from running `UPDATE` or `DELETE` on the table.
- **Kept forever.** Every login writes a row with an IP address. That is personal data we keep with no end date, and it is the table that grows fastest on Neon's free storage.
- **Gaps:** sign-up and profile edits (`PATCH /users/me`) aren't recorded.
- **No way to tell** whether a row was changed after the fact (A2).

## 2. Goals, non-goals, anti-goals

**Goals**

- G1. **One contract** (`app/contracts/audit.py`, stdlib and pydantic only) that says what an audit entry is: actor, action, target, changes, reason code, context. Another project copies this file unchanged.
- G2. **One shape for changes:** `changes = {field: [old, new]}` in its own column, with a `diff()` helper and redaction for personal fields. Status changes become `{"status": ["pending", "accepted"]}`.
- G3. **Still atomic:** an entry is written in the same transaction as the change, before the commit. If the change rolls back, there is no entry.
- G4. **A boundary:** `app/modules/audit` imports only `app.core` and `app.contracts`. Actor names come through a port (`ActorDirectory`) that the marketplace implements in `app/integrations/audit.py`. `tests/contract/test_boundaries.py` enforces it.
- G5. **Append-only in the database:** a trigger refuses `UPDATE`, `DELETE` and `TRUNCATE` unless the retention job has switched it on for its own transaction.
- G6. **Retention and privacy:** IP addresses are wiped after 90 days, login and password-reset rows are deleted after 90 days, everything else after 2 years. All three numbers are settings. It runs in the 2-hourly tick we already have.
- G7. **Existing data migrates in place:** same table, same ids, old shapes converted to the new `changes` column by the migration. The admin page and its links keep working.
- G8. **Fill the gaps:** `user.registered` and `user.profile_updated`.
- G9. (Phase A2) **Tamper evidence:** a hash chain sealed by the tick, a verify endpoint, and the chain head printed in the GitHub Actions log as an outside witness.
- G10. **Extraction-ready:** if audit becomes its own service, the call sites stay the same. Only the writer changes, publishing to the outbox instead of inserting (§9).

**Non-goals (this project)**

- Row-level change capture of every table (that is what postgresql-audit does; Ahmed chose not to).
- Recording reads ("who viewed this booking").
- Failed login attempts. Structured logs and the rate limiter already cover these, and storing them would fill the table with attacker data.
- CSV export, alerting on audit entries, and a separate audit database.

**Anti-goals (would be a failure even if it works)**

- An entry that contains text a traveler or provider typed (booking notes, cancellation reasons, messages), an email address, a phone number or a password hash. The one kind of typed text allowed is an **admin's** moderation reason, in its own `note` field (§6).
- A business action that fails or gets slower because of auditing. The write is one `INSERT` in a transaction that already exists, plus nothing else.
- Waking Neon more often. Retention and sealing ride on the existing tick, with no new schedule.
- Breaking an existing link or filter on the admin page.

## 3. Constraints

| Constraint | Consequence |
| --- | --- |
| Free hosting with no card: Railway Free, Neon Free (limited storage, 100 CU-hours a month), GitHub Actions. | No new service or schedule. Retention keeps the table small. Retention deletes at most 1000 rows per tick. |
| The tick (`POST /internal/tick`, `modules/jobs/router.py`) has a 25 s budget and runs jobs in order. | Two new jobs, `audit_retention` and (A2) `audit_seal`, run last and are cheap. |
| The outbox and notifications work exactly as they are (PRs 22–25). | Audit does not subscribe to domain events (§9 explains why). |
| Project rules: UTC, one PR per phase, CI green, Claude merges, stop after each phase for Ahmed to test. | Two phases, two PRs (§12). |
| Code work runs on Ahmed's PC through Remote Control, and C: is nearly full. | No new dependencies. Only `hashlib`, `json` and things we already use. |

## 4. Options compared (decided)

| | Option | Verdict |
| --- | --- | --- |
| **A** | **Grow our own module:** contract, boundary, one shape for changes, append-only trigger, retention, optional hash chain. | **Chosen.** Keeps the 16 call sites and the admin page. Records intent ("approved a tour, reason code X"), not only row changes. Async-native. Small on storage. |
| B | Hybrid: A plus postgresql-audit triggers on a few tables. | Not now. It would add a second table of full-row snapshots, `sqlalchemy-utils`, and a sync-SQLAlchemy actor mechanism. It can be added later for one table if a real need appears. |
| C | postgresql-audit only. | Rejected. It records which rows changed, not why. Its actor tracking targets sync SQLAlchemy and Flask. Full row copies on every change. The admin page would have to be rewritten. |
| D | Feed audit from the event outbox. | Rejected as the main path (§9). Kept as the extraction path. |

## 5. Architecture

```text
 marketplace modules (auth, users, providers, tours, bookings, reviews, catalog, settings, ...)
        │  await audit.record(session, AuditEntry(...))        same transaction as the change
        │  (or the old record_audit(...) shim, kept for one release)
        ▼
 ┌───────────────────────────── app/modules/audit ─────────────────────────────┐
 │ service.py    record(): entry -> row, adds context (ip, request id, source)  │
 │ models.py     AuditEvent (table audit_events, append-only trigger)          │
 │ repository.py filters + keyset pages (no join to users)                     │
 │ router.py     GET /admin/audit-events, (A2) GET /admin/audit-events/verify  │
 │ ports.py      ActorDirectory protocol                                       │
 │ retention.py  purge(): wipe old IPs, delete expired rows                    │
 │ seal.py       (A2) hash chain                                               │
 └──────────────────────────────────────────────────────────────────────────────┘
        ▲ imports only app.core.* and app.contracts.*
        │
 app/contracts/audit.py   AuditEntry, ActorType, diff(), REDACTED     (stdlib + pydantic)
 app/integrations/audit.py  UserActorDirectory (reads users), wired in main.py
 app/modules/jobs/router.py  Job("audit_retention"), (A2) Job("audit_seal")
```

Notifications keeps its injected writer, now typed with the contract's `AuditEntry`.

## 6. The contract (`app/contracts/audit.py`)

```python
ActorType = Literal["user", "system", "service"]
REDACTED = "[hidden]"
Change = list  # [old, new]: JSON scalars, or REDACTED

class AuditEntry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    action: str            # "<entity>.<verb>", lower snake case, 3-80 chars, regex-checked
    entity_type: str       # "tour", "booking", "settings", ...
    entity_id: UUID | None # None only for singletons such as settings
    actor_id: UUID | None  # None for the system
    actor_type: ActorType = "user"   # "system" is enforced when actor_id is None
    changes: dict[str, Change] | None = None
    reason: str | None = None        # a CODE such as "no_answer", never free text (regex [a-z_]{1,40})
    note: str | None = None          # an ADMIN's typed moderation reason, max 500 chars; nothing else
    metadata: dict[str, JsonScalar | list[JsonScalar]] | None = None  # small, flat facts: audience, counts

def diff(before: Mapping[str, Any], after: Mapping[str, Any], *,
         redact: Collection[str] = ()) -> dict[str, Change]:
    """Fields whose value changed, as [old, new]. Enums give .value, dates give ISO text,
    Decimals and UUIDs give str. A redacted field shows [REDACTED, REDACTED]: we know it
    changed, not what it was."""
```

Why `reason` and `note` are separate fields: today `metadata.reason` holds either a code (`no_answer`, `traveler_suspended`) or the text an admin typed when suspending or rejecting. For a user suspension, the audit log is the **only** place that text is kept (`users/schemas.py`: "The reason is kept in the audit log. The user does not see it."), so it must stay. Splitting it into a code (`reason`) and admin text (`note`) lets the website filter by code. It also means a check can make sure only admin-only actions ever carry a `note`: the writer refuses a `note` unless the action is in `ADMIN_NOTE_ACTIONS` (suspend, reject, hide). **Decision for Ahmed: §14 Q1.**

Context (IP, request id, user agent) isn't in the contract. The writer fills it in from `app.core.request_id` and a context var set by middleware, so call sites don't need to pass `request` any more.

## 7. Data model and migration (`0011_audit_service`)

New columns on `audit_events` (all additive):

| Column | Type | Backfill |
| --- | --- | --- |
| `actor_type` | text NOT NULL, CHECK in ('user','system','service'), default 'user' | `'system'` where `actor_id IS NULL` |
| `changes` | JSONB NULL | from the old shapes, see below |
| `reason` | text NULL | `metadata->>'reason'` when it is a known code |
| `note` | text NULL | `metadata->>'reason'` when it is not a known code (admin text) |
| `source` | text NOT NULL default 'tour-marketplace' | default |
| `user_agent` | text NULL, max 200 | none |

Backfill in SQL, in the migration, one statement per old shape:

1. `metadata ? 'changes'` → `changes = metadata->'changes'`, remove the key (catalog, settings).
2. `metadata ? 'from' AND metadata ? 'to'` → `changes = {"status": [from, to]}`, remove both keys (providers, tours, bookings, reviews, users).
3. `metadata ? 'business_name'` → merge `{"business_name": [from, to]}` into `changes`. `metadata.fields` becomes the other changed fields as `[REDACTED, REDACTED]`.
4. `metadata ? 'reason'` → `reason` if it is one of the known codes, else `note`. The key is removed from `metadata`.
5. `metadata = '{}'` afterwards → NULL.

Downgrade reverses 1–4 and drops the columns. The migration test (`tests/integration/test_migrate.py`) seeds one row of each old shape and checks the result both ways.

**Append-only trigger** (same migration):

```sql
CREATE FUNCTION audit_events_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF current_setting('audit.maintenance', true) = 'on' THEN
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
  END IF;
  RAISE EXCEPTION 'audit_events is append-only' USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE TRIGGER audit_events_no_update BEFORE UPDATE OR DELETE ON audit_events
  FOR EACH ROW EXECUTE FUNCTION audit_events_guard();
CREATE TRIGGER audit_events_no_truncate BEFORE TRUNCATE ON audit_events
  FOR EACH STATEMENT EXECUTE FUNCTION audit_events_guard();
```

Only `retention.purge()` (and test cleanup) runs `SET LOCAL audit.maintenance = 'on'`, which lasts until the end of its own transaction. To be honest about it: the app's database user owns the table and could drop the trigger. This protects against bugs and mistakes, not against someone with the database password. A2's hash chain is what detects that.

Indexes: add `(action, created_at)` for the action filter, and a partial index `WHERE ip_address IS NOT NULL` on `created_at` so the IP wipe stays cheap.

## 8. Writing, reading, retention

### 8.1 Writer

```python
async def record(session: AsyncSession, entry: AuditEntry) -> AuditEvent:
    """Add to the caller's transaction (the caller commits). Context comes from context vars."""
```

- `record_audit(...)` stays as a thin shim that builds an `AuditEntry` (old `metadata.from/to` → `changes.status`), so phase A1 can switch call sites module by module. A1 still ends with every call site on `record()` and the shim deleted. The shim is only there to keep each commit green.
- A middleware sets `audit_context` (IP, user agent cut to 200 chars). The IP rule doesn't change: `request.client.host`, which already respects the proxy headers set up for Railway.
- Size guard: a serialised entry over 8 KB raises in tests and in development, and in production it is logged and cut down to field names only. An oversized diff never breaks the business action.

### 8.2 Call sites (A1 switches all 16)

| Module | Actions | Change |
| --- | --- | --- |
| auth | `user.logged_in`, `user.password_reset`, **new** `user.registered` | actor = the user |
| users | `user.suspended/reactivated`, **new** `user.profile_updated` | `changes.status`. Profile: `diff(redact={"email","phone"})`, `name` in full |
| providers | approve/reject/suspend/resubmit, `provider.profile_updated` | `changes.status`. Profile: `business_name` in full, others redacted (same rule as today) |
| tours | submit/approve/reject/unpublish/hide/restore/archive, featured/unfeatured | `changes.status` / `changes.featured` |
| bookings | created/accepted/rejected/cancelled/completed | `changes.status`, `reason` code, `metadata.travelers` |
| reviews, catalog, settings | as today | `changes` |
| announcements, notifications, events_admin | as today | `metadata` (audience, type) |

### 8.3 Read API (additive, nothing removed)

`GET /admin/audit-events` gains the fields `actor_type`, `changes`, `reason`, `note`, `source` and the filter `actor_type`. `metadata` stays. Actor names come from `ActorDirectory.names(session, ids)`. The marketplace implementation reads `users`, exactly the query that's in the repository today. OpenAPI, the access matrix and the generated docs are regenerated as usual.

Website: `describe.ts` reads `changes` (one renderer for every action) and gains the two new actions. The detail row shows "status: pending → accepted" for every change. A filter for "Done by the system" is added. Links from the user and provider pages are unchanged.

### 8.4 Retention (`audit/retention.py`, tick job `audit_retention`)

Per tick, in one transaction with `SET LOCAL audit.maintenance = 'on'`:

1. `UPDATE ... SET ip_address = NULL, user_agent = NULL WHERE created_at < now - AUDIT_IP_RETENTION_DAYS (90) AND ip_address IS NOT NULL` (≤ 1000 rows)
2. `DELETE ... WHERE action IN ('user.logged_in','user.password_reset') AND created_at < now - AUDIT_SESSION_RETENTION_DAYS (90)` (≤ 1000)
3. `DELETE ... WHERE created_at < now - AUDIT_RETENTION_DAYS (730)` (≤ 1000)

It returns the counts, which show up in the tick response. In A2, step 3 only deletes sealed rows and moves the chain anchor (§10).

## 9. The outbox: why audit doesn't consume it, and where it fits

We looked at turning domain events (`BookingAccepted`, ...) into audit entries in a relay subscriber. We aren't doing that, because:

1. **Half of what we audit has no event** (logins, settings, catalog, featuring, review hiding). We'd still need direct writes, so there would be two paths and two shapes.
2. **Events carry personal data on purpose** (recipient email and name, for notifications). Audit must not copy that.
3. **An event is a promise to tell someone. An entry is a record of who acted.** The same action would be audited twice, or we'd need dedupe rules between the two.
4. A direct `INSERT` in the same transaction already gives the guarantee that the outbox exists to provide.

**Where the outbox fits: extraction.** When audit becomes its own service, `record()` changes from "insert into `audit_events`" to "`publish(session, AuditRecorded(entry))`" into `event_outbox` in the same transaction. The relay ships it to the audit service's HTTP ingest, which is idempotent on the entry id. No call site changes. `AuditEntry` is already the wire format, and A1 adds it to `docs/events/` as JSON Schema next to the other events.

## 10. Phase A2: tamper evidence (optional, Ahmed can drop it)

- Migration `0012_audit_seal`: `seq BIGINT GENERATED ALWAYS AS IDENTITY`, `hash BYTEA NULL`, plus a table `audit_chain (id smallint PK = 1, head_seq, head_hash, anchor_seq, anchor_hash, sealed_at)`.
- **Seal job** (tick, after retention): takes up to 2000 unsealed rows with `created_at < now - 5 min` (so a slow transaction can't commit a lower `seq` later), in `seq` order, under `SELECT ... FOR UPDATE` on the `audit_chain` row. `hash = sha256(prev_hash || canonical_json(row))`. `canonical_json` covers every column except `ip_address`, `user_agent` (wiped by retention) and `hash`. Sealing writes `hash` with `audit.maintenance` on.
- **Retention** deletes only sealed rows, in `seq` order, and sets `anchor_seq/anchor_hash` to the last deleted row, so verification starts from the anchor.
- **Session rows** (`user.logged_in`, `user.password_reset`) stay out of the chain, because their 90-day deletion would leave holes. They're the least valuable to forge and the most numerous.
- **Verify:** `GET /admin/audit-events/verify?from_seq=` recomputes up to 5000 rows within 10 s and returns `{ok, checked, first_bad_seq, head_seq}`, so it can be called again to continue.
- **Outside witness:** the tick response includes `audit_head: {seq, hash}`. GitHub Actions keeps the job log for 90 days. If someone rewrites history in the database, the published heads no longer match. It's free and needs no new service.
- Website: a "Check integrity" button on the Audit log page.

## 11. Reuse kit (how another project adopts it)

Copy:

1. `app/contracts/audit.py` (no changes)
2. `app/modules/audit/` (no changes)
3. Migration: one fresh migration made from `docs/audit/schema.sql`, which A1 adds (the final table, trigger and indexes, no backfill)
4. `frontend/src/features/admin/audit/` (only `describe.ts` is project-specific: entity and action labels)

Provide:

1. An `ActorDirectory` (who is user X): about 10 lines
2. `AUDIT_SOURCE` and the three retention settings
3. Register `audit.retention.purge` (and `seal`) in whatever scheduler the project has
4. Call `record(session, AuditEntry(...))` in the same transaction as each change

`docs/audit/README.md` (written in A1) holds this checklist, the action naming rule (`<entity>.<past-tense verb>`) and the privacy rules.

## 12. Delivery order (becomes the plan)

| Phase | PR | Content |
| --- | --- | --- |
| **A1** | `feat/audit-a1` | Contract + `diff()`, boundary test, migration 0011 with backfill + trigger, writer + context middleware, switch all 16 call sites, two new actions, ActorDirectory port, retention job, API fields, website reads `changes`, `docs/audit/`. Stop for Ahmed to test. |
| **A2** | `feat/audit-a2` | Hash chain, seal job, anchor-aware retention, verify endpoint, chain head in the tick output, "Check integrity" button. Stop for Ahmed to test. |

## 13. Testing

- **Unit:** `diff()` (types, redaction, no-change), `AuditEntry` validation (action regex, system actor, reason code), canonical JSON is stable (A2).
- **Contract:** the boundary test extends to `app/modules/audit`. `docs/events/` and `docs/openapi.json` are current.
- **Integration:** every existing audit test still passes after the switch. Rollback leaves no row. The trigger refuses UPDATE, DELETE and TRUNCATE, and allows them with maintenance on. Retention wipes IPs, deletes by policy and respects the batch limit. Migration up/down with each old shape. API filters and new fields. Each new action is written.
- **A2:** seal a chain, tamper with one row (with maintenance on), verify finds the exact `seq`. Retention plus anchor still verifies. Two concurrent ticks don't double-seal.
- **Frontend:** `AuditLog.test.tsx` covers the `changes` renderer and the system filter.
- `tests/conftest.py:delete_everything` sets `audit.maintenance` before it deletes `audit_events`.

## 14. Questions for Ahmed (each has a default)

- **Q1.** Admin-typed reasons (suspend, reject, hide) stay in the audit log, in a separate `note` field that only admins see. For user suspensions it's the only copy. *Default: yes.* The alternative is a `suspension_reason` column on the user, which is more work for little gain.
- **Q2.** Retention: IP addresses 90 days, logins and password resets 90 days, everything else 2 years. *Default: yes.*
- **Q3.** Build A2 (hash chain), or stop after A1. *Default: build it* (it's the most interesting learning piece, and it costs nothing to run).

## 15. Left to the builder

Exact names of the helper functions, the size-guard cut-down format, and whether the shim is removed in the last commit of A1 or in a follow-up commit within the same PR.
