# Design system

The website's look follows a reference site Ahmed chose (a hotel booking site in Egypt): its colours,
type, spacing, rounding and component shapes. Its logo, name, photos and text are **not** used.
The values were read from the reference site's stylesheets on 2026-12-13.

All tokens live in one place: [`frontend/src/styles/index.css`](../../frontend/src/styles/index.css)
(the `@theme` block). Components use the token names (`bg-primary`, `rounded-card`, `shadow-card`),
never raw hex values, so a later rebrand is one file.

## Look and feel

Light, calm and picture-led. Pages that show tours are white and let the pictures speak
(`data-paper` on the page's outer element); forms, lists and dashboards keep a cool grey page with
white floating surfaces. Deep navy for text, headings, actions and full-width bands, and turquoise
as the accent: the main button on navy or on a picture, never text on white. Generous rounding (12 to 24px), soft navy-tinted
shadows, one typeface (Poppins). Medium density, about 48px between page sections.

## Colour

| Token                                 | Value                             | Use                                                         |
| ------------------------------------- | --------------------------------- | ----------------------------------------------------------- |
| `primary`                             | `#003366`                         | Buttons, headings, links, focus ring                        |
| `primary-hover`                       | `#002244`                         | Button hover                                                |
| `primary-light`                       | `#0a4a7a`                         | Gradients (drawer header, hero)                             |
| `primary-soft`                        | `#eef3f8`                         | Selected and hovered rows, info alerts                      |
| `accent`                              | `#40e0d0`                         | Text and icons **on navy only**; surfaces and bars anywhere |
| `accent-deep`                         | `#14b8a6`                         | Footer link hover                                           |
| `accent-text`                         | `#0f766e`                         | Teal text on white (prices)                                 |
| `background`                          | `#f0f2f5`                         | Page behind forms and lists                                 |
| `surface` / `surface-muted` / `field` | `#ffffff` / `#f4f6f9` / `#f4f6f9` | Cards / quiet panels / inputs                               |
| `foreground`                          | `#1a2332`                         | Body text                                                   |
| `muted-foreground`                    | `#556275`                         | Secondary text                                              |
| `band`                                | `#eef6f7`                         | A quiet full-width band between white sections              |
| `border` / `border-strong` / `input`  | `#e8ecf2` / `#e2e5ea` / `#7b899e` | Card, header and input edges                                |
| `footer`                              | `#0d2b45`                         | Footer background                                           |
| `danger-hover`                        | `#b91c1c`                         | Hover of buttons that end something                         |
| `danger` / `success` / `star`         | `#dc2626` / `#15803d` / `#f5b301` | Errors / confirmations / ratings                            |

## Type

Poppins 300 to 700, self-hosted from `@fontsource/poppins` (Latin only), so no request goes to
Google. Body 16px/24px. Headings in navy, 700, `-0.01em`:

| Role                          | Size                                                           |
| ----------------------------- | -------------------------------------------------------------- |
| Hero title                    | 2.25rem, 2.75rem from `md`, 3.75rem from `lg`; line-height 1.1 |
| Tour title                    | `clamp(1.75rem, 4vw, 2.625rem)`, line-height 1.15              |
| Home page section titles      | `clamp(1.625rem, 3vw, 2.25rem)`, line-height 1.25              |
| Other page and section titles | `clamp(1.25rem, 2.5vw, 1.75rem)`, line-height 1.3              |
| Card titles                   | 1.0625rem to 1.25rem, 600                                      |
| Small text                    | 13 to 14px                                                     |
| Header links                  | 15px, 500                                                      |
| Footer titles                 | 12px, 700, uppercase, letter-spaced                            |

## Shape and depth

| Token                             | Value                                                       | Use                                                                                       |
| --------------------------------- | ----------------------------------------------------------- | ----------------------------------------------------------------------------------------- |
| `rounded-control`                 | 10px                                                        | Small controls, menu items                                                                |
| `rounded-button`, `rounded-input` | 12px                                                        | Buttons, inputs                                                                           |
| `rounded-card`                    | 16px                                                        | Cards, alerts, panels                                                                     |
| `rounded-panel`                   | 24px                                                        | Sign-in panel, booking card, image cards (picture tiles and the hero search box use 20px) |
| `shadow-card`                     | `0 1px 3px rgb(0 51 102/.04), 0 4px 12px rgb(0 51 102/.05)` | Cards                                                                                     |
| `shadow-button`                   | `0 4px 14px rgb(0 51 102/.22)`                              | Primary buttons                                                                           |
| `shadow-menu`                     | navy-tinted, layered                                        | Dropdowns                                                                                 |
| `shadow-panel`                    | `0 20px 50px rgb(0 0 0/.12)`                                | Sign-in panel, hero search box                                                            |
| `shadow-booking`                  | `0 14px 44px rgb(0 51 102/.16)`                             | The booking card of a tour                                                                |

Widths: page content 1320px, header 1400px. Gutters 16px on phones and 24px from `sm` up.

## Components

| Component                           | Where                                             | Notes                                                                                                                                                                                            |
| ----------------------------------- | ------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Button                              | `components/ui/button.tsx`                        | `primary`, `accent`, `outline`, `inverse` (on dark), `danger` (ends something), `ghost`, `link`; `loading` blocks double submits                                                                 |
| Input, Textarea, PasswordInput      | `components/ui/`                                  | Filled grey, white with a navy ring on focus                                                                                                                                                     |
| FormField                           | `components/ui/form-field.tsx`                    | Label, hint and error tied to the input for screen readers                                                                                                                                       |
| Alert                               | `components/ui/alert.tsx`                         | `info`, `success`, `danger`                                                                                                                                                                      |
| Card                                | `components/ui/card.tsx`                          | White, hairline border, soft shadow                                                                                                                                                              |
| Select                              | `components/ui/select.tsx`                        | The system's own list, styled like Input                                                                                                                                                         |
| EmptyState, LoadError, Skeleton     | `components/ui/states.tsx`                        | Nothing found, failed to load (with a retry), still loading                                                                                                                                      |
| Modal                               | `components/ui/modal.tsx`                         | A question over the page; on phones its buttons stack, the action first                                                                                                                          |
| ActionDialog                        | `components/ui/action-dialog.tsx`                 | A button and the question it asks first, with an optional field; explains in the open window when things changed meanwhile                                                                       |
| LeaveGuard                          | `components/ui/leave-guard.tsx`                   | Asks before typed changes are lost                                                                                                                                                               |
| InfiniteList, FilterLinks           | `components/ui/`                                  | A list with "Load more"; filters as links, so they are in the address                                                                                                                            |
| LoadOne                             | `components/ui/load-one.tsx`                      | Loading, not found and failed, for a page about one thing                                                                                                                                        |
| Badge                               | `components/ui/badge.tsx`                         | A state as an icon and words, never colour alone. The status badges are made of it                                                                                                               |
| Section, Quote, BackLink            | `components/ui/`                                  | A titled card; somebody's own words; the way back up                                                                                                                                             |
| Switch                              | `components/ui/switch.tsx`                        | Something that is on or off; the browser's own checkbox underneath                                                                                                                               |
| Stepper                             | `components/ui/stepper.tsx`                       | A small number with minus and plus                                                                                                                                                               |
| TourCard, TourPhoto, Rating         | `features/tours/components/`                      | A photo with the text under it, without a box; a navy stand-in when a photo is missing or fails; "New" on the photo until there is a review                                                      |
| ApprovedProvider                    | `features/tours/components/`                      | The provider's name with the approval mark                                                                                                                                                       |
| BookingCard, DatePicker, BookingBar | `features/tours/components/`                      | Price, a month with its dates as a list, and the way to the form. Below 1024px the button sits in a bar at the bottom of the screen                                                              |
| CancellationBar                     | `features/cancellation/`                          | The periods of a policy as a bar; a table above three periods                                                                                                                                    |
| Destinations, FeaturedTours         | `pages/home/`                                     | Four places as picture tiles, each with a photo of a tour there, and up to eight as links; the navy band of featured tours                                                                       |
| FilterPanel, ActiveFilters          | `features/tours/components/`                      | Side panel on desktop, bottom sheet on phones; each filter in use can be removed                                                                                                                 |
| Features                            | `features/tours/components/Features.tsx`          | What the provider confirmed about a tour, with check marks                                                                                                                                       |
| TourFeatures                        | `features/provider/tours/TourFeatures.tsx`        | Yes, No or Not answered for each feature, saved together                                                                                                                                         |
| Gallery                             | `features/tours/components/`                      | Photos that open in a full-screen viewer                                                                                                                                                         |
| DateLeaf                            | `features/bookings/components/`                   | The tour date as a leaf of a tear-off calendar; grey when the trip is off                                                                                                                        |
| StatusBadge                         | `features/bookings/components/`                   | Booking status as a Badge                                                                                                                                                                        |
| Details                             | `features/bookings/components/`                   | Label and value rows; empty values are left out                                                                                                                                                  |
| ListPanel, ListRow, ListHead        | `components/ui/list-panel.tsx`                    | White ground for a list; a row is stacked where it is narrow and a line of a table where it is wide. The columns are in the `columns.ts` of each area                                            |
| FilterTabs                          | `components/ui/filter-tabs.tsx`                   | The states of a list as links on top of its panel, the rare ones in a menu                                                                                                                       |
| Panel, PanelLink, PanelRows         | `components/ui/panel.tsx`                         | A titled box whose rows reach its edges, such as on a dashboard                                                                                                                                  |
| StatTiles, StatTile                 | `components/ui/stat-tiles.tsx`                    | The numbers on top of a dashboard. Each leads to what it counts                                                                                                                                  |
| AdminList                           | `features/admin/components/AdminList.tsx`         | A list with its total and a way out of filters                                                                                                                                                   |
| Filters                             | `features/admin/components/Filters.tsx`           | Search, choices and days that live in the address                                                                                                                                                |
| OnePage, StatusCard                 | `features/admin/components/OnePage.tsx`           | The page about one thing: where it stands, what that means, what an admin can do                                                                                                                 |
| NotificationBell                    | `features/notifications/NotificationBell.tsx`     | In the header on every screen size: the number of unread ones (turquoise on navy, "9+" above 9), and a menu with the latest 8                                                                    |
| DeliveryDrawer                      | `features/admin/notifications/DeliveryDrawer.tsx` | Details from the right side, full width on phones                                                                                                                                                |
| BarChart, StepBars                  | `components/charts/`                              | One number over time, explored with the pointer or the arrow keys, always with a table next to it; steps with a bar each. Navy only: one series a chart                                          |
| NumberTable, FigureTile, ScrollBox  | `features/insights/parts.tsx`                     | The tables and figures of the reports; a wide or long table scrolls in its own box                                                                                                               |
| WorkFrame                           | `components/layout/WorkFrame.tsx`                 | Around every provider and admin page: a navy menu at the side from 1024px, below it a bar at the bottom of the screen with "More" for all pages. Turquoise marks the current page and what waits |
| SiteFrame                           | `components/layout/SiteFrame.tsx`                 | The header and footer around every other page                                                                                                                                                    |
| Header                              | `components/layout/SiteHeader.tsx`                | Sticky, 64px, links with a growing underline, account menu, drawer on phones. See-through at the top of a page with a `data-hero`; style that state with the `over-hero:` variant                |
| Footer                              | `components/layout/SiteFooter.tsx`                | Dark navy, four columns                                                                                                                                                                          |

Icons: [Lucide](https://lucide.dev), which matches the reference site's thin stroke icons.

## Where this differs from the reference site, and why

1. **Turquoise text on white** has 1.6:1 contrast (the minimum is 4.5:1). Turquoise is used only on
   navy here; teal text on white uses `accent-text`.
2. **Grey text** `#64748b` falls just under 4.5:1 on the grey page, so `muted-foreground` is a
   little darker.
3. **Three near-identical navies** are reduced to one primary with one hover shade.
4. **Focus**: every button, link and field has a visible focus ring; the reference site has none on
   buttons.
5. **Hover-only prices** on home cards are shown all the time, since phones have no
   hover.
6. **Motion** is reduced to nearly nothing when the visitor's system asks for reduced motion.
7. **The hero picture** is a photo of the pyramids of Giza by Warren LeMay, from
   [Wikimedia Commons](<https://commons.wikimedia.org/wiki/File:Pyramids_of_Giza,_Giza,_GG,_EGY_(47850616922).jpg>).
   It is dedicated to the public domain ([CC0](https://creativecommons.org/publicdomain/zero/1.0/)),
   so the page names no source. A photo that asks for a credit can't take its place. Real photos
   only: no drawings.
