import { http, HttpResponse } from "msw";

import type { components } from "@/api/schema";

type User = components["schemas"]["UserOut"];
type Notification = components["schemas"]["NotificationOut"];

export const API = "*/api/v1";

export function makeUser(overrides: Partial<User> = {}): User {
  return {
    id: "0b9f6f5e-8f62-4c43-9a51-6f0f2b1a1c01",
    name: "Mona Hassan",
    email: "mona@example.com",
    role: "traveler",
    status: "active",
    phone: null,
    created_at: "2026-12-01T10:00:00Z",
    provider: null,
    ...overrides,
  };
}

export function tokenFor(user: User, accessToken = "access-1") {
  return { access_token: accessToken, expires_in: 900, token_type: "bearer" as const, user };
}

export function apiError(status: number, code: string, details: unknown = null) {
  return HttpResponse.json(
    { error: { code, message: `${code} from the API`, details, request_id: "req-123" } },
    { status },
  );
}

export function page<T>(items: T[], nextCursor: string | null = null) {
  return { items, page: { limit: 12, next_cursor: nextCursor, prev_cursor: null } };
}

/** No refresh cookie: the visitor is signed out. */
export const signedOut = [http.post(`${API}/auth/refresh`, () => apiError(401, "UNAUTHENTICATED"))];

/** A marketplace without any tours, destinations or categories yet, or a list of features. */
export const emptyMarketplace = [
  http.get(`${API}/tours`, () => HttpResponse.json(page([]))),
  http.get(`${API}/search/tours`, () =>
    HttpResponse.json({
      items: [],
      understood: { words: "", features: [], ignored: [] },
      mode: "full",
      closest_only: false,
    }),
  ),
  http.get(`${API}/destinations`, () => HttpResponse.json([])),
  http.get(`${API}/categories`, () => HttpResponse.json([])),
  http.get(`${API}/tour-features`, () => HttpResponse.json([])),
];

/** A traveler who has not booked anything. */
export const noBookings = [http.get(`${API}/me/bookings`, () => HttpResponse.json(page([])))];

export function makeNotification(overrides: Partial<Notification> = {}): Notification {
  return {
    id: "01a27000-0000-7000-8000-000000000001",
    type: "booking_accepted",
    category: "bookings",
    title: "Booking accepted",
    body: "Valley of the Kings on Dec 20, 2026 is confirmed for 2 travelers.",
    link: "/account/bookings/b1",
    created_at: "2026-12-19T10:00:00Z",
    read_at: null,
    ...overrides,
  };
}

/** An inbox that remembers what was read, and notes what it was asked to do. */
export function serveInbox(start: Notification[], nextCursor: string | null = null) {
  let items = start;
  const asked: string[] = [];
  const read = (n: Notification) => ({ ...n, read_at: n.read_at ?? "2026-12-19T12:00:00Z" });
  const handlers = [
    http.get(`${API}/notifications/unread-count`, () =>
      HttpResponse.json({ count: items.filter((n) => !n.read_at).length }),
    ),
    http.get(`${API}/notifications`, ({ request }) => {
      const query = new URL(request.url).searchParams;
      asked.push(`list ${query.get("unread") ?? "false"} ${query.get("cursor") ?? "-"}`);
      const shown = query.get("unread") === "true" ? items.filter((n) => !n.read_at) : items;
      return HttpResponse.json(page(shown, nextCursor));
    }),
    http.post(`${API}/notifications/read-all`, () => {
      asked.push("read all");
      items = items.map(read);
      return new HttpResponse(null, { status: 204 });
    }),
    http.post(`${API}/notifications/:id/read`, ({ params }) => {
      asked.push(`read ${String(params.id)}`);
      items = items.map((n) => (n.id === params.id ? read(n) : n));
      return new HttpResponse(null, { status: 204 });
    }),
  ];
  return { asked, handlers };
}

/** Nothing has happened yet that somebody should know about. */
export const emptyInbox = serveInbox([]).handlers;

/** A valid refresh cookie for this user: the app restores the session on start. */
export function signedInAs(user: User) {
  return [
    http.post(`${API}/auth/refresh`, () => HttpResponse.json(tokenFor(user))),
    http.post(`${API}/auth/logout`, () => new HttpResponse(null, { status: 204 })),
  ];
}
