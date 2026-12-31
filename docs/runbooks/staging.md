# The staging site

<https://tour-packages-staging.ara4eed21.workers.dev>, with the API at <https://tour-packages-staging.up.railway.app>. It always runs `main`. Everything on it is made up, and a bar on every page says so. Search engines are told to stay away.

It shares nothing with the live site: no database, no bucket, no secret. Emails, payments, the AI, Google sign-in, the bot check, scheduled jobs and traces are off, and it doesn't have their keys. It sleeps when nobody uses it, so the first page can take half a minute.

## Signing in

The accounts are those of [the seed](../../backend/scripts/seed.py). The password is `SEED_PASSWORD`, and the admin's is `ADMIN_PASSWORD`: Railway → environment **staging** → `tour-packages-staging` → **Variables**. Anybody can also make an account.

Each start adds the sample data that is missing, and new dates, so there is always something to book.

## The first setup

1. **Neon:** a second project, Frankfurt, Postgres 17, with the buckets `tour-images` (`public_read`) and `media-private` (`private`). A project of its own, because each has its own 100 compute hours.
2. **Railway:** in the same project, an environment `staging` with a service `tour-packages-staging`: this repository, branch `main`, root directory `/backend`, health check `/health`, Serverless on, EU West, draining 30 seconds, overlap 10 seconds, port `8000`. Don't turn **Wait for CI** on: it would wait for the Staging run, which waits for the deploy.
3. **Its variables:** as in [deploy](deploy.md#settings), each secret made new, and nothing for the services that are off:
   - `ENVIRONMENT=staging`, `SAMPLE_DATA=on`, `SEED_PASSWORD` (12 characters or more)
   - `DATABASE_URL`, `JWT_SECRET`, `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `SITE_URL`, `PORT`, `BOOKING_EXPIRY_INTERVAL_SECONDS=0`, and the `S3_…` ones
4. **Cloudflare:** a second Worker `tour-packages-staging` from this repository: root directory `frontend`, branch `main`, no builds of other branches, build watch paths `*`, build command `npm run build`, deploy command `npx wrangler deploy --env staging`, and the build variables `TEST_SITE=on` and `MEDIA_ORIGIN` (the start of the staging bucket's address, without a path).

**`SAMPLE_DATA=on` opens known accounts.** The seed therefore does nothing unless `ENVIRONMENT` is `staging`, the password is a new one, and the database is empty or already a sample.

## When the Staging run fails

- `… is not live after 1200 s`: the version didn't start. Railway → **Deployments** shows why; Cloudflare → **Deployments** for the website.
- Anything else names the step, for example `booking: 500 instead of 201`. The live site isn't touched. Fix it with a pull request.

By hand, from `backend/`: `python scripts/smoke.py https://tour-packages-staging.ara4eed21.workers.dev --write`.

## Starting over

Neon → the staging project → **SQL Editor**: `DROP SCHEMA public CASCADE; CREATE SCHEMA public;`. Look twice that it is the staging project. Then redeploy the service in Railway.
