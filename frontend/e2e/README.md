# Journeys

Tests in a real browser, with nothing pretended: the built website behind the Cloudflare Worker, the
API, and a database of their own.

| File                   | What it checks                                                                                                                                                                                                                                                                                                                             |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `story.journey.ts`     | One story with all three roles: a provider registers and is approved, makes a tour that is approved, a traveler books it, the provider accepts and completes it, the traveler reviews it. Each hears about it from the bell                                                                                                                |
| `analytics.journey.ts` | One visit from the search to the booking request: exactly the expected events, without an account or a typed word, nothing more once it is switched off, all of it in the admin's report, and what a provider sees                                                                                                                         |
| `cancel.journey.ts`    | A traveler cancels one accepted booking early, for free, and one a few hours before the start, with the penalty they were shown. The provider reads both                                                                                                                                                                                   |
| `policy.journey.ts`    | An admin adds a cancellation policy and a provider chooses it for a live tour. A traveler who has the form open reads it before their request is sent, and their older booking keeps its terms                                                                                                                                             |
| `features.journey.ts`  | A provider answers two features of a live tour. A visitor filters by both, finds it, and reads them on its page, without the one that was answered with no                                                                                                                                                                                 |
| `search.journey.ts`    | A visitor searches with a sentence from the home page, removes one of the filters it was understood as, and opens a tour. Another searches in Arabic, and for something that isn't there, which an admin then reads. The rules and saved answers read the sentences: there is no AI here                                                   |
| `price.journey.ts`     | A provider gives one date of a tour a higher price. A traveler reads "From" on the card and the tour's page, books that date, and the booking has its price                                                                                                                                                                                |
| `payment.journey.ts`   | An admin switches on online payments for a provider. A traveler pays for an accepted booking on the fake payment page: the first card is declined, the second payment works although its message gets lost. The admin refunds a part, the provider sees their share and saves a bank account, the traveler cancels, and the rest goes back |
| `payout.journey.ts`    | An admin pays a provider for one of two bookings and adds the bank's confirmation. The provider reads the receipt, which prints alone, and confirms it. The second one gets a problem report and is cancelled, and its booking is ready again                                                                                              |
| `pages.journey.ts`     | Every kind of page: accessibility with [axe](https://github.com/dequelabs/axe-core) (WCAG 2.2 A and AA), and nothing wider than a screen of 320 or 375 pixels                                                                                                                                                                              |
| `crash.journey.ts`     | A tour's page gets an answer it can't handle. The person sees a message with a way out, and the API hears the kind of error and the place in the code, nothing more                                                                                                                                                                        |
| `site.journey.ts`      | Security headers, the size of the first download, the keyboard, staying signed in                                                                                                                                                                                                                                                          |

Each runs twice, as a desktop and as a phone. Every test also fails when a script breaks, when the
security headers refuse something, or when the API answers with a 5xx.

## Run them

You need what [backend/README.md](../../backend/README.md) asks for (uv, and Postgres on port 5433),
and Chrome. In `frontend/`:

```powershell
npm run test:journeys
```

That builds the website, and starts the Worker on port 8788 and the API on port 8010. **The database
`tpm_e2e` is deleted and made again each time.** Your own data is in another database, and
[the script](../../backend/scripts/serve_journeys.py) refuses one whose name does not end in `_e2e`.

- One file: `npm run test:journeys -- story`. One size: `npm run test:journeys -- --project phone`.
- See it happen: add `--headed`, or `--ui` to step through it.
- Edge instead of Chrome: `$env:PW_CHANNEL = "msedge"`.
- Another database: `$env:E2E_DATABASE_URL`.

Port 8788 must be free, so that the tests never use a preview with the live API. An API that already
runs on port 8010 is used as it is: stop it when a change doesn't show.

## Write one

- Find things as a person does: by role, label and text.
- The tests share one database and run side by side. Make your own data for anything you change, with
  a name nobody else uses.
- Wait for what the person would see, never for a number of seconds.
- A new kind of page also goes into the list in `pages.journey.ts`.
