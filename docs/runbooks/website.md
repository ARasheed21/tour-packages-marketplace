# The website on Cloudflare

The website runs on Cloudflare's free plan, which needs no credit card: the pages are plain files, and a small [Worker](../../frontend/worker/index.ts) passes `/api/*`, `/docs` and `/openapi.json` on to the API on Railway. Why one address: [ADR 7](../adr/0007-frontend-same-origin.md).

## Every change

Merge a pull request to `main`: Cloudflare builds it for the [staging site](staging.md). [The release button](release.md) then moves the branch `live`, and Cloudflare builds that for the live one in a few minutes.

Before that, the `journeys` check on the pull request has run the whole story of a booking in a real browser, with the real API: [frontend/e2e](../../frontend/e2e/README.md).

Somebody who has the website open keeps the old version until they reload. If they open a kind of page they had not visited yet, the website reloads itself once to get the new version; if that fails too they see "This page didn't load" with a button. Nobody needs to empty a cache: browsers keep the files, but ask each time whether they are still current. Don't change that to a longer caching time, because Cloudflare answers a missing file with the start page, and a browser would keep that as the script.

A change to both the API and the website reaches the two hosts at slightly different times. Add new things to the API first, in their own pull request, when the website can't work without them.

## The first setup

1. **Cloudflare → Workers & Pages → Create → import a repository:** allow access to this repository only, then set:
   - Project name `tour-packages` (the `name` in [wrangler.jsonc](../../frontend/wrangler.jsonc)), production branch `live`
   - Build command `npm run build`, deploy command `npx wrangler deploy`, root directory `frontend`
   - Builds for other branches: off
   - Under the build settings, **Build watch paths:** include `*`. With `frontend/*`, a release that only changes the API would not rebuild the website, and the test after the release would wait for its version in vain
2. **One secret on both sides.** Make it with `openssl rand -hex 32`, and save the same value as
   - `EDGE_SECRET` in Cloudflare → the Worker → Settings → Variables and Secrets, type **Secret** (its older name `PROXY_SECRET` works too)
   - `PROXY_SECRET` in Railway → the service → Variables

With the secret the API believes the visitor's address that the Worker sends. Once the API has `ORIGIN_LOCK=enforce`, it also refuses every call without it, so **a missing or different secret takes the website down**; change it as [incidents](incidents.md#a-secret-leaked) says. While the lock only reports, everything works without the secret, but all visitors share one rate limit: five new accounts and 30 page loads by signed-in people a minute for everybody, and above that signed-in people look signed out. So set it before you share the address. Nobody outside can use a made-up address, because they don't have the secret.

To check it, log in on the website and look at `ip_address` of that login in the audit log. It must be your own address, as <https://www.cloudflare.com/cdn-cgi/trace> shows it.

## What the Worker does

In this order ([frontend/worker/edge](../../frontend/worker/edge)); the API checks everything again itself:

| Step | Answers itself with |
| --- | --- |
| Only `/api/*`, `/docs` and `/openapi.json`, and known methods | `404`, `405` |
| Calls made by another Cloudflare Worker (`CF-Worker` header), whose visitor address can be made up. Only the payment callback may come from one | `403 FORBIDDEN` |
| The block list of Admin → **Blocked addresses**. It uses its last copy and fetches a new one at most once a minute, when a request goes to the API anyway. A change takes up to two minutes | `403 BLOCKED` |
| Bodies over 1 MB (photos through the API: 10 MB) | `413` |
| 600 requests a minute from one address, 60 on `/api/v1/auth/*`. Approximate, per Cloudflare location (`ratelimits` in [wrangler.jsonc](../../frontend/wrangler.jsonc)) | `429` |
| Public tours, categories, destinations and reviews are kept for 60 seconds for visitors who are not signed in. For a day after that, a visitor still gets the last answer at once while the Worker fetches a new one for the next visitor, so nobody waits for the sleeping server. The page asks again after a few seconds and shows the new answer. So a tour that was just hidden can still be seen by a few visitors, but not booked. The `X-Edge-Cache` header says `HIT`, `STALE` (the last answer) or `MISS` | the kept answer |
| Asks the API, for at most 30 seconds. Reads are tried a second time when Railway does not answer | `502 UPSTREAM_UNAVAILABLE`, `504 UPSTREAM_TIMEOUT` |

Each request leaves one line in Cloudflare → the Worker → **Observability** with its `request_id`, which is the same id as in Railway's log. An answer from the cache or a refusal has no line in Railway.

The Worker also starts the API's scheduled jobs every 30 minutes, for which it needs the secret `JOBS_API_KEY`: [the scheduled tick](deploy.md#the-scheduled-tick).

## Turning on the bot check

[Turnstile](https://developers.cloudflare.com/turnstile/) is free and needs no card. It guards registering and "Forgot password", and signing in after three wrong passwords from one address. It is off until both keys are set. **Set them in this order**, or nobody can register in between:

1. Cloudflare → **Turnstile** → **Add widget**: any name, hostnames `tour-packages.ara4eed21.workers.dev` and `localhost`, mode **Managed**, pre-clearance off. The website asks for the quiet form of it: only somebody it is unsure about sees a box to tick.
2. The **site key** (public): Cloudflare → the Worker → Settings → **Build** → Variables: `VITE_TURNSTILE_SITE_KEY`. Then retry the last build, and wait until it is live.
3. The **secret key**: Railway → Variables: `TURNSTILE_SECRET`.
4. Register a new account on the website. Then try the same in `/docs`, where there is no check to pass: `403 HUMAN_CHECK_FAILED`.

To turn it off, remove `TURNSTILE_SECRET` in Railway. If Turnstile itself is down, the API lets people through and logs `human_check_skipped`.

## Google sign-in

The website carries the public Google client id. A build variable `VITE_GOOGLE_CLIENT_ID` replaces it
(for another Google project); an empty value turns the button off. The button also hides itself
when the API has no `GOOGLE_CLIENT_ID`. A new website address must be added in Google Cloud →
Google Auth Platform → Clients → "Tour Packages website" → Authorized JavaScript origins.

## Rolling back

Cloudflare → the Worker → **Deployments** → the last good version → **⋮** → **Rollback**. It takes effect at once. The next [release](release.md) deploys again, so revert the bad change on GitHub too.

A rollback of the website does not touch the API or the data. If the API is the broken part, see [Rolling back](rollback.md). If the change was in both, roll back the website first: the older website works with the newer API, but not always the other way around.

## Limits of the free plan

100,000 requests to the Worker a day, answers from its cache included. Over that, the pages still open, but `/api/*` gets Cloudflare's error 1027 until midnight UTC. Page files are unlimited, and there are 3,000 build minutes a month.

## Trying the hosted version on a PC

`npm run preview:worker` in `frontend/` builds the website and runs it as Cloudflare would, with the live API. Use `npx wrangler dev --var API_ORIGIN:http://localhost:8000` after a build to use the API on your PC.
