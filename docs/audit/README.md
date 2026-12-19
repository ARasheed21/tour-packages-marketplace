# The audit log

Who did what, to which thing, when, from where, and what exactly changed. The module is built to
be copied into another project. The design and its reasons are in the
[spec](../superpowers/specs/2026-12-19-audit-service-design.md).

## Writing an entry

```python
await record(
    session,
    AuditEntry(
        actor_id=admin.id,
        action="tour.rejected",
        entity_type="tour",
        entity_id=tour.id,
        changes={"status": ["pending_review", "rejected"]},
        note=reason,
    ),
)
await session.commit()
```

- **Before the commit, in the same transaction as the change.** If the change rolls back, so does
  its entry. Never after the commit, and never in a background task.
- `diff(before, after, redact={...})` makes `changes` from two mappings and leaves out what stayed
  the same.
- The writer adds the address, browser, request id and application itself. A middleware
  (`AuditContextMiddleware`) keeps them for the request, so nothing has to be passed along. What
  the system does (`actor_id=None`) gets no address, even inside a request.
- An entry over 8192 characters is an error in development. In production only its field names are
  kept and `audit_entry_too_large` is logged, so that auditing never breaks what is being audited.

### Names

`<entity>.<past-tense verb>`, in lower snake case: `tour.approved`, `user.profile_updated`. Use a
new verb for a new meaning, and never rename one: old entries keep the old name.

## Privacy

- No text that a traveler or provider typed, and no email address, phone number or password. People
  type phone numbers into notes, so the entry says that there was a change, not what it said.
- A personal field goes into `redact`: it shows as `["[hidden]", "[hidden]"]`.
- `reason` is a code, such as `no_answer`. What an **admin** types when they suspend, reject or
  hide goes into `note`, which only admins can read. Only the actions in `ADMIN_NOTE_ACTIONS` may
  carry one, or `AuditEntry` refuses it. For a suspended account it is the only copy.

## Append-only

A trigger refuses every `UPDATE`, `DELETE` and `TRUNCATE` of `audit_events`, except in a
transaction that ran `SET LOCAL audit.maintenance = 'on'`. Only retention and the tests' cleanup
do, and a test fails if other code tries. This protects against mistakes. It does not stop someone
who has the database password, because the application's user owns the table.

## Retention

`retention.purge()` runs at the end of every scheduled tick, at most 1000 rows per step. The tick
answers with the three counts.

| Step | Default | Setting | Count |
| --- | --- | --- | --- |
| Wipe the address and browser | after 90 days | `AUDIT_IP_RETENTION_DAYS` | `audit_ip_wiped` |
| Delete sign-ins and password resets | after 90 days | `AUDIT_SESSION_RETENTION_DAYS` | `audit_sessions_deleted` |
| Delete everything else | after 730 days | `AUDIT_RETENTION_DAYS` | `audit_deleted` |

## Using it in another project

Copy:

1. `backend/app/contracts/audit.py`. Only `ADMIN_NOTE_ACTIONS` is about this marketplace.
2. `backend/app/modules/audit/` and `backend/app/core/audit_context.py`. They import only
   `app.core` (database, settings, pagination, request id, admin check) and `app.contracts`, which
   `tests/contract/test_boundaries.py` enforces for the module.
3. [`schema.sql`](schema.sql), as the first migration.
4. `frontend/src/features/admin/audit/`. Only the labels in `describe.ts` are about this
   marketplace.

Provide:

1. An `ActorDirectory` (`ports.py`): the names of some user ids, about 10 lines. Here it is
   `app/integrations/audit.py`, set as `app.state.audit_actors`.
2. `AUDIT_SOURCE` and, if the defaults don't suit, the three retention settings.
3. `AuditContextMiddleware`, inside whatever finds the visitor's real address.
4. `purge` in the project's scheduler.
5. A `record()` next to each change.

## If it becomes a service of its own

Only `record()` changes: instead of inserting a row it publishes the entry to the outbox, in the
same transaction, and the relay brings it to the audit service. The call sites stay the same.
[`AuditEntry.schema.json`](../events/AuditEntry.schema.json) is already the format. Audit does not
listen to the domain events, because half of what it records has none, and they carry personal
data that must not end up here.
