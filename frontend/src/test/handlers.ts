import { http, HttpResponse } from "msw";

import type { components } from "@/api/schema";

type User = components["schemas"]["UserOut"];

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

/** No refresh cookie: the visitor is signed out. */
export const signedOut = [http.post(`${API}/auth/refresh`, () => apiError(401, "UNAUTHENTICATED"))];

/** A valid refresh cookie for this user: the app restores the session on start. */
export function signedInAs(user: User) {
  return [
    http.post(`${API}/auth/refresh`, () => HttpResponse.json(tokenFor(user))),
    http.post(`${API}/auth/logout`, () => new HttpResponse(null, { status: 204 })),
  ];
}
