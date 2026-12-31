# Rolling back

## The new version is broken

Which part? The older website works with the newer API, but not always the other way around. So the website may go back alone. If the API has to, and the release changed both, take the website back first.

1. **The API:** Railway → environment **production** → the service → **Deployments** → the last good one → **⋮** → **Rollback**. It reuses the old image. The free plan only offers this for 24 hours after a deployment was replaced. Later, revert the change on GitHub and [release](release.md) that.
2. **The website:** Cloudflare → **Workers & Pages → tour-packages → Deployments** → the last good one → **⋯** → **Rollback**.
3. A rollback of the API also brings back the variables of that time. If a secret was replaced since, set it again.
4. Check `/ready`, then log in.
5. The branch `live` still names the bad version. Leave it: fix the fault with a pull request, and the next release goes on from there.

How long it takes, from [the drills](#drills) on the staging site: about a minute for the API, and a quarter of a minute for the website.

This works without touching the database, because migrations only add things in the release that introduces them. The older version sees that the database is ahead of it, says so in the deploy log, and starts anyway. Versions from before 2026-12-12 cannot do that: they refuse to start once a migration after `0006` is applied, so do not roll back past that day. Do not run `alembic downgrade` on the hosted database: it deletes data.

### Back past prices per date (migration `0033`)

Older versions don't know that a date can have its own price: they show and book every date at the tour's price. Look first which dates that is about, and close those that would sell for too little, or tell the provider:

```sql
SELECT t.title, d.date, d.price_per_person AS own, t.price_per_person AS tour
FROM tour_dates d JOIN tours t ON t.id = d.tour_id
WHERE d.price_per_person IS NOT NULL AND d.starts_at > now() AND d.status = 'open';
```

If the older version stays for longer, save that list and clear the prices, so that they don't come back by surprise with the next deploy. The price log has to know about it:

```sql
WITH own AS (
  SELECT id, tour_id, price_per_person FROM tour_dates
  WHERE price_per_person IS NOT NULL AND starts_at > now() FOR UPDATE
), logged AS (
  INSERT INTO price_changes (id, tour_id, tour_date_id, old_price, new_price)
  SELECT gen_random_uuid(), tour_id, id, price_per_person, NULL FROM own
)
UPDATE tour_dates SET price_per_person = NULL WHERE id IN (SELECT id FROM own);
```

The first scheduled tick of the newer version, once it is back, corrects the "from" prices.

### Back past price suggestions (migration `0034`)

Nothing to do. Older versions ignore the new tables, and prices taken from a suggestion are normal prices of a date. Suggestions left open end by themselves when the newer version is back.

## Drills

On 31 December 2026, on the staging site, with somebody asking for a page every two seconds:

| What was wrong | What happened | Time |
| --- | --- | --- |
| A version that can't start | Railway gave up on it and kept the one before. Every page worked meanwhile | 87 s until it gave up |
| A version that starts, but its search finds nothing | The [short test](release.md) failed at "a search" | 60 s to deploy, 2 s to notice |
| Taking that version back | The old image ran, and the short test passed | 54 s, and 6 s for the test |
| An older website | The old pages were back. For four seconds some visitors still got the newer ones | 12 to 16 s |
| [Switching to a restored database](backups.md#how-long-a-restore-takes) | No page failed | 80 s |

The goal is 10 minutes. What the drills can't time is a person who has to notice, so look at the Release run until it is green.

## The website can't reach the API after a change of the edge

Railway → Variables: set `ORIGIN_LOCK` to `report`. The API then answers calls without the edge secret again, about a minute later. This is also needed before rolling the website back to a version from before 2026-12-22 if that version has no secret. To stop the bot check, remove `TURNSTILE_SECRET`.

## The data is broken

Neon can go back 6 hours on the free plan.

1. Stop writes: Railway → the service → the active deployment → **⋮** → **Remove**.
2. Neon → **Backup & Restore** → choose a moment before the damage → restore. Neon keeps the old state as a separate branch.
3. Redeploy the service and check `/ready`.

Everything people did after that moment is lost, and images are not restored: deleted ones stay deleted. For anything smaller, create a branch from the past moment, and copy the missing rows from it.

For more than 6 hours, or when Neon itself is the problem, use [the daily copy](backups.md#restoring).
