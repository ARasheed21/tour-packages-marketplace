# Frontend Phase 6: final quality pass

- Date: 2026-12-13
- Approved plan: "React frontend: analysis and phased plan" (Claude Doc, approved by Ahmed on 2026-12-13)
- Execution: native (built in one session, one fresh review of the whole branch at the end)

## Goal

One complete story with all three roles works in a real browser, on a PC and on a phone, for
everybody including people who use a keyboard or a screen reader. It is checked on every pull
request. Nobody loses a booking without being told.

## Decisions

| Topic | Decision |
| --- | --- |
| Full journeys | Playwright, in `frontend/e2e`, against the built website behind the real Worker (`wrangler dev`), the real API and its own database. So the security headers and the `/api` passing are tested too |
| The story | A provider registers, the admin approves them, they make a tour with a photo and a date, the admin approves it, a traveler books, the provider accepts, the trip is completed, the traveler reviews it, and the review is on the tour's page |
| Accessibility | axe (WCAG 2.2 A and AA) on every kind of page, at desktop and phone size. No exceptions list |
| Phone layouts | The same pages at 320 and 375 pixels: nothing may be wider than the screen |
| Security headers | Checked in the journeys: the headers are there, and no page causes a policy error |
| Speed | Files with a fingerprint in their name come from the cache: ten minutes without asking, then for 30 days at once with a fresh copy fetched behind it. Not a year, because Cloudflare answers a missing file with the start page, and a browser would keep that. A test keeps the first download under a limit |
| Emails | An admin's cancellation goes to both sides. Requests closed by a suspension go to whoever waited for the other side. Same daily limits as other booking emails |
| Not included | An email to the provider when a traveler cancels. A link in the password email |

## Tasks

1. **API: emails** for admin cancellations and for requests closed by a suspension, and the website's texts about them.
2. **Keyboard and screen readers.** Focus and announcement after a page change, after a filter is removed, "no tours match", a long provider description.
3. **Journeys**, axe, phone widths and headers, with a `journeys` check on GitHub.
4. **Speed.** Caching, first download, `robots.txt`.
5. **Guides.** Running, rolling back, running the journeys.
6. **Review, PR, merge, live check.**

## Review focus

1. A suspension whose emails can't be built or sent must still succeed, and answer quickly.
2. Nobody reads the other side's contact details in an email.
3. Moving the focus on a page change must not take it away from a form, a dialog or "Load more".
4. Journeys that pass although the page is broken, or that fail now and then.
