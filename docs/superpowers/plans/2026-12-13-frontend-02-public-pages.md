# Frontend Phase 2: public pages, then online

- Date: 2026-12-13
- Approved plan: "React frontend: analysis and phased plan" (Claude Doc, approved by Ahmed on 2026-12-13)
- Execution: native (built in one session, one fresh review of the whole branch at the end)
- Look: [the design system](../../frontend/design-system.md)

## Goal

Visitors can find a tour and read everything about it, on a PC and on a phone, and the website is
online at a free Cloudflare address that passes API calls on to Railway.

## Decisions

| Topic | Decision |
| --- | --- |
| Addresses | `/tours?…` and `/tours/<id>/<slug>`. The id finds the tour; the slug is for people, and a wrong one is corrected in the address bar |
| Filters | They live in the address, so a search can be shared and "back" works. Values the API would refuse are ignored, not sent |
| Lists | 12 tours a page and "Load more", because the API has cursors. The keyboard focus moves to the first new tour |
| Booking | Not yet (Phase 3). The tour page shows dates with places left and says booking opens soon |
| Empty marketplace | The live database has no tours. Home and list say so plainly and invite providers |
| Slow first answer | The API sleeps when idle. Reads and the session check retry gateway errors with growing waits |
| Hosting | Cloudflare Worker with static files. Only `/api/*` runs code. Photos come straight from the Neon bucket |
| Visitor address | The Worker sends `X-Visitor-IP` and `X-Proxy-Secret`. The API believes the address only with the right secret (`PROXY_SECRET`, 32 characters or more) |
| Going live | Cloudflare builds `main` itself, like Railway. No deploy keys in GitHub |

## Tasks

1. **API: visitor address behind Cloudflare.** `ClientIpMiddleware(app, header, proxy_secret)`,
   `Settings.proxy_secret`. Tests: right secret, wrong secret, no secret, two values, not an
   address, and that two visitors behind the proxy have their own rate limit.
2. **Data layer.** `features/tours/api.ts` (query options), `features/tours/search.ts`
   (address to filters and back), `lib/format.ts` (money, dates in UTC, days, places).
3. **Shared pieces.** Tour card, photo with a fallback, rating, skeletons, select, empty and error
   states, scroll restoration.
4. **Home.** Search bar in the hero, featured tours, destinations, newest tours, how it works.
5. **Tour list.** Search, filters (a drawer on phones), chips for active filters, sorting.
6. **Tour page.** Photos with a full-screen view, facts, included and not included, dates, reviews,
   provider.
7. **Worker.** `frontend/worker/index.ts`, `wrangler.jsonc`, `public/_headers` with a content
   security policy. Tested with a pretend API and with `wrangler dev`.
8. **Docs.** Deploy guide, threat model, ADR 7, READMEs, design system.
9. **Check and ship.** Real browser at desktop and phone sizes, axe, review, PR, merge, deploy,
   live check.

## Review focus

1. A filter address typed or shared with wrong values (`min_price=abc`, unknown destination) must
   show a usable list, not an error.
2. Tours without photos, with broken photos, with very long words or 20,000 characters of text.
3. A date with no places left, a tour with no dates, a tour with no reviews.
4. Someone who calls Railway directly with a made-up `X-Visitor-IP` must not get past a limit.
5. The API asleep: the first visit waits and recovers, and a signed-in person is not shown as
   signed out.
