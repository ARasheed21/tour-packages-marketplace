# Rolling back

## The new version is broken

1. Railway → the service → **Deployments** → the last good one → **⋮** → **Rollback**. It reuses the old image. The free plan only offers this for 24 hours after a deployment was replaced. Later, revert the change on GitHub instead.
2. A rollback also brings back the variables of that time. If a secret was replaced since, set it again.
3. Check `/ready`, then log in.

This works without touching the database, because migrations only add things in the release that introduces them. The older version sees that the database is ahead of it, says so in the deploy log, and starts anyway. Versions from before 2026-12-12 cannot do that: they refuse to start once a migration after `0006` is applied, so do not roll back past that day. Do not run `alembic downgrade` on the hosted database: it deletes data.

## The website can't reach the API after a change of the edge

Railway → Variables: set `ORIGIN_LOCK` to `report`. The API then answers calls without the edge secret again, about a minute later. This is also needed before rolling the website back to a version from before 2026-12-22 if that version has no secret. To stop the bot check, remove `TURNSTILE_SECRET`.

## The data is broken

Neon can go back 6 hours on the free plan.

1. Stop writes: Railway → the service → the active deployment → **⋮** → **Remove**.
2. Neon → **Backup & Restore** → choose a moment before the damage → restore. Neon keeps the old state as a separate branch.
3. Redeploy the service and check `/ready`.

Everything people did after that moment is lost, and images are not restored: deleted ones stay deleted. For anything smaller, create a branch from the past moment, and copy the missing rows from it.

For more than 6 hours, make your own copies:

```bash
pg_dump --format=custom --file=backup.dump '<Neon address>'
```
