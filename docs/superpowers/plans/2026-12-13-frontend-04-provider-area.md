# Frontend Phase 4: provider area

- Date: 2026-12-13
- Approved plan: "React frontend: analysis and phased plan" (Claude Doc, approved by Ahmed on 2026-12-13)
- Execution: native (built in one session, one fresh review of the whole branch at the end)
- Look: [the design system](../../frontend/design-system.md)

## Goal

An approved provider can create a tour with photos and dates, send it for review, and answer and
complete booking requests, on a PC and on a phone. Other providers see where their application
stands and what to do next.

## Decisions

| Topic | Decision |
| --- | --- |
| Addresses | `/provider`, `/provider/profile`, `/provider/tours?status=…`, `/provider/tours/new`, `/provider/tours/<id>`, `/provider/tours/<id>/dates`, `/provider/bookings?status=…&tour=…&date=…`, `/provider/bookings/<id>` |
| Approval | Read from `GET /provider/profile`, not from the sign-in answer, which can be 15 minutes old |
| Waiting or rejected providers | Tours and bookings show the application's status and the reason instead of tools. A rejected one edits the profile and sends it again |
| Suspended providers | Can look at tours and bookings, but every change is hidden (the API refuses them) |
| Dashboard | What needs the provider: requests (the first to run out on top), finished trips to complete, rejected tours, then the next trips. No totals: the API has none |
| New tour | Only a title. The rest is filled in on the tour's page, in any order, and saved as a draft |
| Locked tours | Live, in review, hidden and archived tours show their details without a form, and say why. A live one can be taken offline, after a warning that it needs a new review |
| Send for review | Saves open changes first. A checklist names what is missing |
| Leaving with unsaved changes | Asks first, inside the site and when the tab is closed |
| Photos | Sent at once, one after the other. Photos over 5 MB are made smaller in the browser, because phones take bigger ones. The first photo is the cover |
| Locked while typing | When our team locks the tour, the typed text stays on the page so it can be copied |
| Photo descriptions | Later: the API takes them only with the upload, so they could not be corrected |
| Dates | Add one at a time; the form moves on to the next day. Dates can't be deleted, so they are closed and opened |
| Answer deadline | The API adds `answer_due_at` to a provider's booking while it waits, as travelers have it |
| Decisions over the page | `ActionDialog`, made from the traveler's cancel window, for every "are you sure" |

## Tasks

1. **API.** `ProviderBookingOut.answer_due_at: datetime | None` (pending only). Regenerate
   `docs/openapi.json` and `schema.d.ts`.
2. **Shared pieces.** `components/ui/action-dialog.tsx`; `CancelBooking` uses it and keeps its tests.
3. **Frame, dashboard, profile.** `features/provider/`: `api.ts`, `paths.ts`, `ProviderLayout.tsx`
   (navigation, approval), `DashboardPage.tsx`, `BusinessProfilePage.tsx`.
4. **Tours.** `features/provider/tours/`: list, new, editor, photos, review checklist, locked view.
5. **Dates.** Add, change places, close and open, with the bookings of each date one click away.
6. **Bookings.** List with filters, booking page, accept with an optional message, decline with a
   reason, complete from the tour date on.
7. **Docs, browser check, review, PR, merge, live check.**

## Review focus

1. A long description is typed and the provider leaves the page, or the save fails.
2. An admin approves, rejects or hides the tour while its page is open.
3. The traveler cancels, or the request runs out, while the answer window is open.
4. Photos: too many, too large, not an image, the connection drops after the second of five.
5. Fewer places than are already booked, a date that exists, "today" near midnight UTC.
6. Somebody else's tour or booking address, and an address that is no id.
