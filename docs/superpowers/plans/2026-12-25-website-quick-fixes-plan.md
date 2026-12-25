# Website quick fixes: implementation plan

> For agentic workers: use superpowers:executing-plans and superpowers:test-driven-development.

**Goal:** Visitors see tours at once while the server wakes up, pages stop jumping while they load, and six small things on the website are put right.

**Architecture:** The edge cache answers with its last copy and asks the API again behind the visitor's back. Everything else is in the React app. No change to the API or the database.

## Global constraints

- Same colors, tokens only (`frontend/src/styles/index.css`), and the contrast rules of `docs/frontend/design-system.md`.
- Only anonymous, public answers may be kept. Signed-in people always ask the API, so booking never uses an old price or an old number of places.
- An error never replaces a kept answer, but the API's own "this is gone" (404, 410) removes it.

## Tasks (each: failing test, code, test passes, commit)

1. **Old answers while the server wakes up** (`worker/edge/cache.ts`, `config.ts`, `index.ts`; test `worker/index.test.ts`). After the API's `s-maxage`, an answer up to `STALE_MS` (24 h) old is served as `X-Edge-Cache: STALE` and refreshed once per address through `waitUntil`. The refresh sends none of the visitor's conditional headers. Only the API's own 404 or 410, or an answer that is no longer public, drops the copy here and in Cloudflare's cache. The shared copy carries its own "fresh until".
2. **No jump on the tour page** (`TourPage.tsx`, `spinner.tsx`). The placeholder has the shape of the page and is at least one screen tall, so the footer never moves through view. Dates are asked for together with the tour.
3. **Smaller photos on phones** (`photo-sizes.ts`): phones choose the 960 px file, not the 2048 px one.
4. **Field borders of at least 3:1** (`index.css`, `field.ts`, design system).
5. **Reload once after a new version** (`RouteError.tsx`, `lib/new-version.ts`): only for code that did not load, only when online, at most once a minute.
6. **Small items:** log-out colors from tokens; footer links that fit who is signed in; "New" on cards without reviews; dates without the year while it is clear.

## Edge cases to pin with tests

- API down for hours: the copy stays, and each visit tries again.
- A tour that was hidden: the next answer after the refresh is the 404.
- Two visitors at once: one refresh.
- A refresh that Cloudflare cut off: a later visit may try again.
- Storage blocked, or offline: no reload, the message with the button stays.
- A date more than eleven months away, or in the past, keeps its year.
