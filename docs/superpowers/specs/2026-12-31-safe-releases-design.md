# Safe releases design (reliability phase 5)

Approved by Ahmed on 2026-12-29 as part of the five reliability phases. This page holds the details for building it.

**Goal.** A bad change is stopped before users see it, or taken back within 10 minutes.

## From a merge to the users

| Step | Who | What stops it |
| --- | --- | --- |
| 1. Pull request | Checks | A failing test, a broken contract, old code that can't work with the new database, less test coverage |
| 2. Merge to `main` | Railway and Cloudflare deploy it to **staging** | The health check: the version before stays |
| 3. The workflow **Staging** | Waits until API and website run this commit, then signs up, signs in, searches, books and cancels | Any wrong answer |
| 4. **Actions → Release → Run workflow** | A person | A commit whose CI or Staging run isn't green, or that isn't ahead of live |
| 5. The branch `live` moves to that commit | Railway and Cloudflare deploy it to **live** | The health check |
| 6. The same workflow, on live | Waits for the commit, then only reads | It fails, emails the person, and says how to go back |

## Staging

| Part | Live | Staging |
| --- | --- | --- |
| API | Railway, environment `production`, branch `live` | Railway, environment `staging`, branch `main`. Environments have separate private networks and variables |
| Website | Worker `tour-packages`, branch `live` | Worker `tour-packages-staging`, branch `main`, `wrangler deploy --env staging` |
| Database and photos | Neon project of its own | Another Neon project, so live's 100 compute hours are not shared |
| Data | Real | Sample data only, topped up at every start |
| Emails, payments, AI, Google sign-in, bot check, scheduled jobs, traces | On | Off, and none of their secrets are there |
| Search engines | Welcome | `X-Robots-Tag: noindex`, and a bar on each page says that it is a test site |

It sleeps when nobody uses it.

**Sample data on a hosted database** is dangerous: known accounts would open a real one. So it needs all of these: `SAMPLE_DATA=on`, `ENVIRONMENT=staging`, a `SEED_PASSWORD` of 12 characters or more that isn't the well-known one, and a database without people or with the sample provider in it. A failed sample never stops the API.

## Which version runs

`/health` also answers `version`, the first 12 characters of the commit, when Railway says it. The website has it in its page already (`<meta name="app-version">`). The repository is public, so the commit is no secret.

## The short test

`backend/scripts/smoke.py`, with Python's standard library only, so that a workflow needs no installation. `--write` is refused for any address but staging's and this machine's. It makes a new account at `@example.com` each time, so no password is kept in GitHub. The booking is cancelled at the end, which gives the place back.

## Checks on a pull request

- **Contract:** oasdiff compares `docs/openapi.json` with the one on `live`. A breaking change fails, unless the pull request has the label `breaking-change`. Closes audit finding A3.
- **Old code, new database:** the version on `live` fills a database, this version's migrations run on it, then the old version starts again and passes the short test. That is what a rollback does.
- **Coverage:** shown in the run's summary. Below the number in `pyproject.toml` it fails. The number is raised by hand, never lowered without a reason in the pull request.

## Clean stops

On `SIGTERM` uvicorn takes no new requests and finishes the open ones, for at most 20 seconds. A request has 15. Railway waits 30 seconds before it kills the old copy, and lets the old and the new one overlap for 10. Railway doesn't document its defaults, so we set both.

## Drills on staging, with a clock

1. A version that can't start: Railway must keep the one before.
2. A version that starts but answers searches wrongly: the short test must fail, and a rollback must bring the good one back.
3. The database is replaced by a restored copy.

## Choices

- **A button, not automatic.** Few visitors, so a step-by-step release has too little traffic to judge a version.
- **A branch, not image tags.** Railway and Cloudflare both follow a branch by themselves, so GitHub needs no key of either.
- **No "Wait for CI" on Railway.** It waits for every workflow of the commit. Our Staging workflow waits for Railway, so both would wait for each other.
- **A new project at Neon, not a branch of live's.** A branch copies personal data and shares the hours.
- **Rolling back is a person's click.** Doing it automatically needs a powerful Railway key in GitHub.
