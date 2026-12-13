# Frontend Phase 1: foundation and sign-in

- Date: 2026-12-13
- Approved plan: "React frontend: analysis and phased plan" (Claude Doc, approved by Ahmed on 2026-12-13)
- Change from that plan: instead of choosing between home page designs, the look follows a
  reference site Ahmed picked. See [the design system](../../frontend/design-system.md).

## Goal

A React app with the visual style, the header and menus for each role, and every account page,
working against the real API on a PC. Ahmed can register, log in, reload and stay signed in, and
log out.

## Tasks

1. Scaffold `frontend/` with Vite 8, React 19, TypeScript 5.9 (strict), ESLint, Prettier, Vitest.
2. Generate API types from `docs/openapi.json`; a typed client that adds the access token,
   refreshes it once on `TOKEN_EXPIRED` and repeats the request; errors decided by `code`.
3. Session: token in memory, restore from the refresh cookie on start, one refresh at a time
   across callers (shared promise) and tabs (Web Lock), tabs in step (BroadcastChannel).
4. Design tokens in `src/styles/index.css` from the reference site, with contrast fixes.
5. UI kit: button, input, password input, form field, alert, card, spinner.
6. Layout: sticky header with account menu per role and a drawer on phones, footer, skip link.
7. Pages: home (first version), log in, register (traveler or provider), forgot password, reset
   password, my profile, a first page per role, not found, not allowed, page error.
8. Guards: protected pages send visitors to log in and back; the wrong role sees "not allowed".
9. Tests with a pretend API (MSW) for the client, session and every form; a real-browser check
   with the real API and axe for accessibility.
10. CI: a `frontend` job (contract types, lint, format, types, tests, build) and `npm audit`.

## Not in this phase

Tour pages and search (Phase 2), Cloudflare hosting (Phase 2), bookings (3), provider tools (4),
admin tools (5), Playwright journeys in CI (6).
