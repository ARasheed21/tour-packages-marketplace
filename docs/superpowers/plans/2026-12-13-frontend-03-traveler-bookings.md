# Frontend Phase 3: traveler bookings and reviews

- Date: 2026-12-13
- Approved plan: "React frontend: analysis and phased plan" (Claude Doc, approved by Ahmed on 2026-12-13)
- Execution: native (built in one session, one fresh review of the whole branch at the end)
- Look: [the design system](../../frontend/design-system.md)

## Goal

A traveler can ask for places on a tour, follow the request, cancel it in time, and review the tour
afterwards, on a PC and on a phone.

## Decisions

| Topic | Decision |
| --- | --- |
| Addresses | `/tours/<id>/<slug>/book?date=<date id>`, `/account/bookings?status=…`, `/account/bookings/<id>`, `/account/bookings/<id>/confirmation` |
| Signed out | The form asks to log in or sign up first, then comes back with the date still chosen |
| Providers and admins | The API lets only travelers book, so the tour page tells them so instead of offering the form |
| Words | "Request", not "book now": nothing is paid here, and the provider answers first |
| Double clicks | One `Idempotency-Key` for as long as the details stay the same. Changed details get a new key |
| Places run out meanwhile | The API's answer goes next to the right field, and the dates are loaded again |
| Cancel deadline | The API adds `cancellation_deadline` to a traveler's booking (accepted bookings only count it; a waiting request can be cancelled any time) and `answer_due_at` while it waits. The pages never hard-code 24 or 48 hours, because admins can change both |
| Times | Tour dates are calendar days. Moments (deadlines) are shown in the visitor's own time zone, with its name |
| Fresh answers | Bookings are asked for again when the person comes back to the tab, since the provider may have answered |
| Review | Stars as radio buttons, an optional comment, and a warning that it can't be changed |

## Tasks

1. **API.** `BookingOut.cancellation_deadline: datetime | None` (pending and accepted) and
   `BookingOut.answer_due_at: datetime | None` (pending), from the platform settings. Regenerate
   `docs/openapi.json` and `schema.d.ts`.
2. **Data and rules.** `features/bookings/`: `api.ts` (queries and calls), `paths.ts`, `status.ts`
   (`canCancel(booking, now)`, texts per status), `schemas.ts` (form rules from the tour's group
   size and the date's places).
3. **Tour page.** "Request to book", and each open date leads to the form with that date chosen.
4. **Form and confirmation.** Date, travelers, contact details from the profile, a note, a price
   summary. Sold out, too large, too many open requests, date closed, tour gone.
5. **My bookings.** Filter by status, "Load more", empty states.
6. **Booking page.** What the status means and what comes next, details, the provider's contact
   once accepted, cancel with an optional reason, review.
7. **Docs, browser check, review, PR, merge, live check.**

## Review focus

1. The connection drops after the API saved the booking: pressing the button again must show that
   booking, not make a second one.
2. The last places go while the form is open, down to a date that is now sold out.
3. The provider answers while the cancel window is open, or the deadline passes.
4. A `?date=` that is unknown, sold out or closed must leave a usable form.
5. A booking of a tour that is offline now, very long notes, and somebody else's booking address.
