# Backups

Once a day the whole database is copied to a private GitHub repository, `tour-packages-backups`, outside Neon. Each copy is encrypted, restored into a throwaway database, compared with the original table by table, and only then kept. After 30 days GitHub deletes it.

- **What you can lose:** up to a day of data, more if GitHub skips a run. For damage noticed within 6 hours, [Neon's own restore](rollback.md#the-data-is-broken) loses less.
- **What is not in it:** the photos. They are files in Neon's bucket, and the database only has their addresses. Two analytics tables are copied empty: the raw events (their daily totals are copied) and the daily secrets, which must not outlive their day. So are two search tables: the index, which is made again from the tours, and what visitors typed. Settings and secrets in Railway and Cloudflare are not in it either.
- **Why not here:** this repository is public, and so are the files its runs keep.

The scripts are in [infra/backup](../../infra/backup) and tested in CI. The private repository holds only the three workflows and the copies, and runs the scripts from `main` here.

## The first setup

1. **A passphrase:** 20 characters or more, from your password manager. Keep it there. Without it no copy can ever be opened.
2. **A read-only account:** Neon → **SQL Editor** → paste [reader-role.sql](../../infra/backup/reader-role.sql) with a password of your own (12 characters or more) → Run.
3. **The private repository** `tour-packages-backups`, with the three files of [private-repository](../../infra/backup/private-repository) in `.github/workflows/`. A later change to them here has to be copied there.
4. In its `backup.yml`, replace `HOST` with the host from Neon → **Connect** with *connection pooling off* (`ep-….neon.tech`).
5. There: **Settings → Secrets and variables → Actions → New repository secret**: `BACKUP_DATABASE_PASSWORD` = the password from step 2, and `BACKUP_PASSPHRASE`.
6. **Actions → Backup → Run workflow**. The step "Copy, encrypt and test" must end with "Restored and compared: … all the same".

## How long a restore takes

Once a month the workflow **Drill** in `tour-packages-backups` practises it on GitHub's machine: the newest copy goes into a throwaway database, the API starts on it, and a visitor, a traveler and an admin ask it questions. Emails, payments and the background work are off, and it has no key that could turn them on.

| Drill of the copy from 30 December 2026 (51 tables, 974 rows) | Time |
| --- | --- |
| Get the copy and the programs | 12 s |
| Restore it and compare every table | 1 s |
| Apply newer migrations and start the API | 8 s |
| Ask it questions | 2 s |
| **Together** | **23 s** |

The goal is 60 minutes. The computers need less than one of them, and most of the rest is for a person: noticing the problem, making the new database, and changing the address in Railway.

That last part was practised on the staging site on 31 December 2026. A new database, made from a moment 14 seconds in the past, was ready after 8 seconds. It had everything from before that moment, and not the booking made after it. Railway took 62 seconds to run the API on it, and no page failed meanwhile: the old copy answers until the new one is ready. So what people did in that minute is only in the old database, which is why the steps below stop writes first.

When the data grows, look at the drill's numbers again.

## Restoring

Always into a new, empty database. The live one is not touched until you switch to it.

1. If damage is still happening, stop writes: Railway → the service → the active deployment → **⋮** → **Remove**.
2. **A new database:** Neon → your project → **Databases** → **New database**, for example `restored`. If the Neon account is the problem, make a new Neon project, or use any other Postgres 17 with pgvector 0.8 or later and a certificate from a public authority.
3. Copy its address with *connection pooling off*. In `tour-packages-backups`, save it as the secret `RESTORE_DATABASE_URL`.
4. **Actions → Restore → Run workflow**. Leave the field empty for the newest copy. For an older one, open that day's Backup run and copy the number at the end of its address.
5. It must end with "all the same". Then Railway → Variables: `DATABASE_URL` = the same address, and redeploy. Newer migrations are applied at the start. Emails that were waiting when the copy was made are sent again. Refunds are not: Paymob is asked first.
6. Check `/ready`, sign in, and look at a booking. The restore ended every session, so everybody signs in once more.
7. **Take back again what was taken back since the copy.** Old passwords, suspended accounts and revoked API keys work again, because the copy is older. If the old database still answers, this lists them (put the copy's time in it):

   ```sql
   SELECT created_at, action, entity_type, entity_id FROM audit_events
   WHERE created_at > '2026-01-31 01:43+00'
     AND action IN ('user.password_reset', 'user.suspended', 'user.identity_unlinked',
                    'provider.suspended', 'api_key.revoked')
   ORDER BY created_at;
   ```

   Suspend those accounts and revoke those keys again in the admin pages, and ask the people with a reset password to reset it again. If the old database is gone, make new API keys and revoke the old ones, and tell everybody to check their password.
8. Run [reader-role.sql](../../infra/backup/reader-role.sql) again, in the new database, and put its host and name in `backup.yml`. In the same Neon project the role exists already: leave out the first statement. Then run **Backup** once.
9. Delete the secret `RESTORE_DATABASE_URL`.

To get back only a few rows, do steps 2 to 4, and copy them from `restored` to the live database.

Without GitHub, on a computer with the Postgres 17 programs and gpg (Git Bash on Windows has gpg), with a copy downloaded from a Backup run:

```bash
TARGET_URL='<address of an empty database>' BACKUP_PASSPHRASE='<passphrase>' infra/backup/restore.sh database-….tar.gpg
```

## When it fails

GitHub emails the person who last changed the schedule. The older copies stay.

| The step says | Reason |
| --- | --- |
| `Could not read the source database` | The address in `backup.yml` or the secret `BACKUP_DATABASE_PASSWORD` is wrong, or Neon's free hours are used up |
| `permission denied for table …` | A table made by another account than the usual one. Run the two `GRANT SELECT` lines of `reader-role.sql` again |
| `certificate verify failed` | The server at that address is not the one it says. Compare the address with Neon's; don't go around it |
| `The restored database differs` | The copy cannot be trusted, so it was not kept. Run it again; if it repeats, it is a bug in the scripts |
| `extension "vector" is not available` | The test database has no pgvector. The image in `backup.yml` must be `pgvector/pgvector:pg17` |
| `The restored copy is not right` (Drill) | The copy is complete, but the API can't work with it. The line names the question that failed. Try the same with the version before |
| `the free storage is nearly full` | The copy was saved. Lower `retention-days` in `backup.yml` |

A run that never started sends no email. Look at the list of runs once a month, and at the last **Drill**.
