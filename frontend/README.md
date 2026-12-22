# Website (React)

React 19, TypeScript, Vite, React Router, TanStack Query, React Hook Form with Zod, Tailwind CSS.
The look is described in [the design system](../docs/frontend/design-system.md). Why the website
and the API share one address: [ADR 7](../docs/adr/0007-frontend-same-origin.md).

## Run it on your PC

You need Node.js 22.22 or newer (or 24), and the API running on `http://localhost:8000`
(see [backend/README.md](../backend/README.md)).

```powershell
cd frontend
npm ci
npm run dev
```

Open <http://localhost:5173>. The dev server passes `/api` and `/media` on to the API, so the
browser sees one address and the sign-in cookie works as it will when hosted. If your API runs
elsewhere, copy `.env.example` to `.env.local` and set `API_PROXY_TARGET`.

With the backend's sample data (`uv run python scripts/seed.py`) you can sign in as
`seed-traveler@example.com`, `seed-traveler-2@example.com` (has a finished trip to review),
`seed-provider@example.com` (approved) or `seed-new-provider@example.com` (waiting for approval), all with the password `Passw0rd!`.

The admin area needs an admin, and only a script makes those. In the `backend` folder:

```powershell
$env:ADMIN_EMAIL = "admin@example.com"
$env:ADMIN_PASSWORD = "choose-a-password"
uv run python scripts/create_admin.py
```

## Try the hosted version on your PC

`npm run dev` skips the Cloudflare part. To run the built site with the real Worker and security
headers, against your local API:

```powershell
npm run preview:worker -- --var API_ORIGIN:http://localhost:8000
```

Open <http://localhost:8787>. Photos from a local API show the navy stand-in there, because the
security headers allow only `https` photos. Putting the site online is in
[the website runbook](../docs/runbooks/website.md).

## Checks

| Command                 | What it does                                                         |
| ----------------------- | -------------------------------------------------------------------- |
| `npm test`              | Page and logic tests against a pretend API ([MSW](https://mswjs.io)) |
| `npm run lint`          | ESLint with strict TypeScript rules                                  |
| `npm run typecheck`     | TypeScript                                                           |
| `npm run format:check`  | Prettier (`npm run format` fixes it)                                 |
| `npm run build`         | The files that get hosted, in `dist/`                                |
| `npm run test:journeys` | Whole journeys in a real browser, see [e2e/README.md](e2e/README.md) |
| `npm run api:types`     | Regenerates `src/api/schema.d.ts` from `docs/openapi.json`           |

CI runs all of them, and fails when `src/api/schema.d.ts` is older than the API contract, so an
API change that breaks the website is caught before it merges.

## Layout

```text
src/
  analytics/    counting visits: core/ (sends events, can be copied), our events, page views
  api/          API client, generated types, error handling
  auth/         session: tokens, refresh, the signed-in person, page guards
  app/          providers and routes
  components/   ui/ (buttons, fields...), layout/ (header, footer), brand/
  features/     pages with their forms and logic: auth/, account/, tours/,
                bookings/ (travelers), provider/ (dashboard, own tours, dates, answers),
                cancellation/ (a policy's table of penalties),
                notifications/ (the bell, the inbox, email settings),
                admin/ (approvals, every tour, booking, review and user, catalog,
                cancellation policies, notifications, analytics, settings, audit log)
  pages/        simple pages: home, errors
  styles/       design tokens
  test/         pretend API and render helpers
e2e/            journeys in a real browser, with the real API
worker/         the small Cloudflare program that serves the site and passes /api on
public/_headers security headers for every page
wrangler.jsonc  Cloudflare settings
```
