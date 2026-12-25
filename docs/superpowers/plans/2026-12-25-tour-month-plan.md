# Hero photo and choosing a month: implementation plan

> For agentic workers: use superpowers:executing-plans and superpowers:test-driven-development.

**Goal:** A real photo at the top of the home page, a month in the search there, and on the tour page the dates of one month as a vertical list with a month choice above it.

**Architecture:** `GET /api/v1/tours` gets an optional `month` (`2027-03`): only tours with a date in that month that can be booked, by the tour's own calendar. The month lives in the address of the tours list, and the tour links there pass it on to the tour page. No migration: `uq_tour_dates_tour_id_date` already serves the lookup.

## Global constraints

- Same colors, tokens only. Text contrast at least 4.5:1, touch targets at least 44 px, no sideways scrolling at 320 px.
- A photo needs a license that allows it here, with its author named on the page.
- A link without a month, or with an old `?date=`, keeps working.

## Review focus

- A month in which the tour has no dates, or only sold-out ones, while other months have some.
- The chosen date sells out, and its month has nothing left.
- A month in the address that is over or that is no month at all.
- `?date=` and `?month=` that don't belong together: the date wins.
- December to January; the last day of a month for a visitor west or east of the tour.
- Providers and admins, who see dates without a choice.

## Tasks (each: failing test, code, test passes, commit)

1. **API** (`tours/schemas.py`, `tours/browse.py`, `tours/pricing.py`): the `month` filter, `docs/openapi.json`, `schema.d.ts`.
2. **Search** (`search.ts`, `lib/months.ts`, `FilterPanel.tsx`, `ActiveFilters.tsx`, `HeroSearch.tsx`): "Any month" and the next twelve, on the home page and among the filters.
3. **Tour page** (`use-chosen-date.ts`, `DatePicker.tsx`, `BookingCard.tsx`, `BookingBar.tsx`, `paths.ts`, `TourCard.tsx`): the month choice and the list.
4. **Hero** (`HomePage.tsx`, `assets/`): the photo in sizes for phones and wide screens, its credit, readable text on it.
5. **Docs**: `docs/frontend/design-system.md`.
