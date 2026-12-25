# New look for the home and tour pages: implementation plan

> For agentic workers: use superpowers:executing-plans and superpowers:test-driven-development.

**Goal:** The home page and the tour page look like the approved mock-ups: pictures lead, and on phones the price and the booking button stay in reach.

**Architecture:** Only the React app changes. Pictures of places come from the tours there, so the API and the database stay as they are. The three drawn scenes (hero, tall hero, pyramids) are files of the website until there are real photos.

**Spec:** the mock-ups Ahmed approved on 2026-12-25 (home and tour page, 1280 and 390 px wide).

## Global constraints

- Same colors, tokens only (`frontend/src/styles/index.css`). Turquoise text and icons on navy only.
- No new dependency. Text contrast at least 4.5:1, touch targets at least 44 px, no sideways scrolling at 320 px.
- Nothing visible jumps while a page loads: every placeholder has the shape of what replaces it.

## Review focus

- No featured tour, or one, two or three of them.
- One to twelve destinations, some without any photo.
- A tour whose first dates are all sold out, or whose chosen date sells out while the page is open.
- Dates with different prices: the phone's bar names the price of the chosen date.
- A page that breaks at `/`: the header must not turn white on grey.

## Tasks (each: failing test, code, test passes, commit)

1. **Tour cards without boxes** (`TourCard.tsx`): photo with round corners, place and length, title, approved provider, price. "New" sits on the photo; a rating takes its place in the text. Used on the home, tours and tour pages.
2. **Header** (`SiteHeader.tsx`, `index.css`): "Tours", "Destinations" (`/#destinations`) and "List your tours". See-through with white text while a page with `[data-hero]` is at its top (`over-hero:` variant), solid otherwise. Pages with `[data-paper]` are white.
3. **Home page** (`HomePage.tsx`, `HeroSearch.tsx`, `pages/home/*`): hero, `Destinations` (four picture tiles, up to eight more as links), `FeaturedTours` (a navy band, others below it), new tours, three steps, provider call-out for visitors.
4. **Choosing a date** (`DatePicker.tsx` replaces `TourDates.tsx`, `use-chosen-date.ts`, `BookTour.tsx`): dates are radio buttons, the first open one is chosen, and "Request to book" leads to the form with that date.
5. **Tour page** (`TourPage.tsx`, `Gallery.tsx`, `BookingBar.tsx`, `CancellationBar.tsx`, `MoreTours.tsx`): photos, then title and facts, the booking card on the right from 1024 px, a bar at the bottom of the screen below that, the cancellation periods as a bar (a table above three periods), up to three more tours in the same place.
6. **Docs and journeys**: `docs/frontend/design-system.md`, journeys that look for the dates.
