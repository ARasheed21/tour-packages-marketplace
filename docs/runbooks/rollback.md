# Rolling back

## The new version is broken

1. Render → the service → **Events** → the last good deploy → **Rollback**. It reuses the old image, so it takes about a minute. The free plan keeps the two deploys before the current one.
2. Render turns automatic deploys off after a rollback. Turn them on again after the fix is merged.
3. Check `/ready`, then log in.

This works without touching the database, because migrations only add things in the release that introduces them. Do not run `alembic downgrade` on the hosted database: it deletes data.

## The data is broken

Neon can go back 6 hours on the free plan.

1. Stop writes: Render → the service → **Suspend**.
2. Neon → **Backup & Restore** → choose a moment before the damage → restore. Neon keeps the old state as a separate branch.
3. Resume the service and check `/ready`.

Everything people did after that moment is lost, and images are not restored: deleted ones stay deleted. For anything smaller, create a branch from the past moment, and copy the missing rows from it.

For more than 6 hours, make your own copies:

```bash
pg_dump --format=custom --file=backup.dump '<Neon address>'
```
