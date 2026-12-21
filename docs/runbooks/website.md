# The website on Cloudflare

The website runs on Cloudflare's free plan, which needs no credit card: the pages are plain files, and a small [Worker](../../frontend/worker/index.ts) passes `/api/*` on to the API on Railway. Why one address: [ADR 7](../adr/0007-frontend-same-origin.md).

## Every change

Merge a pull request to `main`. Cloudflare builds `frontend/` and puts it live in a few minutes. Open the website and look at a tour.

Before that, the `journeys` check on the pull request has run the whole story of a booking in a real browser, with the real API: [frontend/e2e](../../frontend/e2e/README.md).

Somebody who has the website open keeps the old version until they reload. If they open a kind of page they had not visited yet, they may see "This page didn't load", and a reload helps. Nobody needs to empty a cache: browsers keep the files, but ask each time whether they are still current. Don't change that to a longer caching time, because Cloudflare answers a missing file with the start page, and a browser would keep that as the script.

A change to both the API and the website reaches the two hosts at slightly different times. Add new things to the API first, in their own pull request, when the website can't work without them.

## The first setup

1. **Cloudflare → Workers & Pages → Create → import a repository:** allow access to this repository only, then set:
   - Project name `tour-packages` (the `name` in [wrangler.jsonc](../../frontend/wrangler.jsonc)), production branch `main`
   - Build command `npm run build`, deploy command `npx wrangler deploy`, root directory `frontend`
   - Builds for other branches: off
   - Under the build settings, **Build watch paths:** include `frontend/*`
2. **One secret on both sides.** Make it with `openssl rand -hex 32`, and save the same value as
   - `PROXY_SECRET` in Cloudflare → the Worker → Settings → Variables and Secrets, type **Secret**
   - `PROXY_SECRET` in Railway → the service → Variables

With the secret the API believes the visitor's address that the Worker sends. Without it everything still works, but all visitors share one rate limit: five new accounts and 30 page loads by signed-in people a minute for everybody, and above that signed-in people look signed out. So set it before you share the address. Nobody outside can use a made-up address, because they don't have the secret.

To check it, log in on the website and look at `ip_address` of that login in the audit log. It must be your own address, as <https://www.cloudflare.com/cdn-cgi/trace> shows it.

## Google sign-in

The website carries the public Google client id. A build variable `VITE_GOOGLE_CLIENT_ID` replaces it
(for another Google project); an empty value turns the button off. The button also hides itself
when the API has no `GOOGLE_CLIENT_ID`. A new website address must be added in Google Cloud →
Google Auth Platform → Clients → "Tour Packages website" → Authorized JavaScript origins.

## Rolling back

Cloudflare → the Worker → **Deployments** → the last good version → **⋮** → **Rollback**. It takes effect at once. The next merge to `main` deploys again, so revert the bad change on GitHub too.

A rollback of the website does not touch the API or the data. If the API is the broken part, see [Rolling back](rollback.md). If the change was in both, roll back the website first: the older website works with the newer API, but not always the other way around.

## Limits of the free plan

100,000 API requests a day. Over that, the pages still open but the API answers `429` until midnight UTC. Page files are unlimited, and there are 3,000 build minutes a month.

## Trying the hosted version on a PC

`npm run preview:worker` in `frontend/` builds the website and runs it as Cloudflare would, with the live API. Use `npx wrangler dev --var API_ORIGIN:http://localhost:8000` after a build to use the API on your PC.
