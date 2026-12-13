# Frontend Phase 5: admin area

- Date: 2026-12-13
- Approved plan: "React frontend: analysis and phased plan" (Claude Doc, approved by Ahmed on 2026-12-13)
- Execution: native (built in one session, one fresh review of the whole branch at the end)
- Look: [the design system](../../frontend/design-system.md)

## Goal

An admin can run the marketplace from the website, on a PC and on a phone: approve providers and
tours, step into bookings, hide reviews, suspend accounts, keep the lists of categories and
destinations, change the platform settings, and read who did what.

## Decisions

| Topic | Decision |
| --- | --- |
| Addresses | `/admin`, and under it `providers`, `providers/<id>`, `tours`, `tours/<id>`, `bookings`, `bookings/<id>`, `reviews`, `users`, `users/<id>`, `categories`, `destinations`, `settings`, `audit-log`. Filters are in the address |
| Dashboard | What waits for an admin first (providers, then tours), then a few totals, each a link to its list |
| Provider and user pages | Added to the 12 planned pages, because bookings, reviews and the audit log have to link to somebody |
| Approving a tour | Sends the `submitted_at` the admin saw, so a version nobody looked at can't go live |
| Decisions in lists | Only where the row shows everything (reviews, categories, destinations). Providers, tours, bookings and users are decided on their own page |
| What an action causes | Said in the window before it happens: a suspension takes tours offline and closes requests, and lifting it does not bring the tours back |
| Own account | No suspend button, as the API refuses it |
| Audit log | A sentence for each event, with the old and new values, and links to what it is about. Request ID and IP address are behind "Technical details" |
| Countries | Chosen from a list, never typed as a code |

## Tasks

1. **API.** `GET /admin/providers/{id}`, and `q` on `GET /admin/providers`.
2. **Shared pieces.** `Badge`, `AreaNav` (the menu strip, from the provider area), neutral texts in
   `InfiniteList` and `LoadOne`, own explanations in `ActionDialog`.
3. **Frame, dashboard, providers, users.**
4. **Tours.** List, review page, and all status changes.
5. **Bookings and reviews.**
6. **Categories, destinations, settings, audit log.**
7. **Docs, browser check, review, PR, merge, live check.**

## Review focus

1. Two admins decide about the same thing at once, or the provider resubmits while the page is open.
2. Approving a tour whose provider is not approved, or a provider whose account is suspended.
3. A review or category leaves the filtered list because of the action taken in its row.
4. Names that make no web address (Arabic only), and names that are taken.
5. Audit events this website doesn't know yet, and events without an actor or entity.
6. Addresses with nonsense filters or ids.
