# Provider and admin pages: implementation plan

> For agentic workers: use superpowers:executing-plans and superpowers:test-driven-development.

**Goal:** The work areas get a frame of their own: a grouped navy side menu (a bar at the bottom on
phones) instead of a strip of 19 links, compact lists instead of tall cards, and dashboards that
start with what waits for an answer. Ahmed approved pictures of this look first.

**Architecture:** Frontend only, no API change. The public header and footer move out of
`AppLayout` into `SiteFrame`; the provider and admin routes sit beside it and use `WorkFrame`.
Lists keep one set of elements (`ul` > `li` > `article`): container queries lay a row out as a
table line where there is room, and stacked where there isn't, such as on phones and dashboards.

**Rules:** same colours and tokens; every filter stays in the address; no page wider than 320px;
printing a receipt shows only the receipt; focus rules of `PageChange` stay.

## Tasks

1. **Frame.** `SiteFrame`, `WorkFrame` (side menu, phone bar, "More" window, skip link target),
   routes, an error page inside each area so the menu survives a page that breaks. Tests: groups,
   current page, numbers, "More" closes after a choice, no public header or footer.
2. **Numbers in the menu.** Provider: requests to answer. Admin: providers, tours, payments and
   payouts that wait. A number that doesn't load is left out.
3. **Lists.** `ListPanel`, `FilterTabs` (main states as tabs, the others under "More states"),
   `ListRow`, `InfiniteList` with a `rows` look. Used by every list in both areas.
4. **Dashboards.** `StatTiles`, groups as panels, time left to answer, visits of 30 days. Visits or
   money that don't load never hide the work.
5. **Dates of a tour.** One line a date, its changes behind one button, adding a date on demand.
   `OwnDatesPage` is split into files on the way.
6. **Checks.** Unit tests, all journeys on desktop and phone, design system document, code review.
