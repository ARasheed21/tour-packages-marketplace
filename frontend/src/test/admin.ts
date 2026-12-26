import { http, HttpResponse } from "msw";

import type { components } from "@/api/schema";

import { API, makeUser, signedInAs } from "./handlers";
import { makeOwnTour, makeProfile, makeProviderBooking } from "./provider";

type Schemas = components["schemas"];

export const ADMIN_ID = "01a26000-0000-7000-8000-000000000001";
export const PROVIDER_ID = "01a26000-0000-7000-8000-000000000002";
export const TRAVELER_ID = "01a26000-0000-7000-8000-000000000003";

/** Signed in as an admin. Nothing waits, so the menu shows no numbers. */
export const asAdmin = [
  ...signedInAs(
    makeUser({ id: ADMIN_ID, role: "admin", name: "Ahmed Admin", email: "admin@example.com" }),
  ),
  ...["providers", "tours", "payments", "payouts"].map((list) =>
    http.get(`${API}/admin/${list}`, () => HttpResponse.json(adminPage([]))),
  ),
];

/** A page of an admin list, which also says how many there are. */
export function adminPage<T>(items: T[], total = items.length, nextCursor: string | null = null) {
  return { items, page: { limit: 20, next_cursor: nextCursor, prev_cursor: null, total } };
}

export function makeAdminProvider(
  overrides: Partial<Schemas["AdminProviderOut"]> = {},
): Schemas["AdminProviderOut"] {
  return {
    ...makeProfile({ id: PROVIDER_ID, approval_status: "pending" }),
    online_payments: false,
    user: { id: "u-p", name: "Omar Fathy", email: "omar@example.com", status: "active" },
    ...overrides,
  };
}

export function makeAdminTour(
  overrides: Partial<Schemas["AdminTourOut"]> = {},
): Schemas["AdminTourOut"] {
  return {
    ...makeOwnTour({ status: "pending_review", submitted_at: "2026-12-12T10:00:00Z" }),
    provider: { id: PROVIDER_ID, business_name: "Nile Trips", approval_status: "approved" },
    ...overrides,
  };
}

export function makeAdminBooking(
  overrides: Partial<Schemas["AdminBookingOut"]> = {},
): Schemas["AdminBookingOut"] {
  return {
    ...makeProviderBooking(),
    completion_hold_note: null,
    contact_email: "mona@example.com",
    provider: { id: PROVIDER_ID, business_name: "Nile Trips" },
    traveler: { id: TRAVELER_ID, name: "Mona Hassan", email: "mona@example.com" },
    ...overrides,
  };
}

export function makeAdminReview(
  overrides: Partial<Schemas["AdminReviewOut"]> = {},
): Schemas["AdminReviewOut"] {
  return {
    id: "r1",
    booking_id: makeProviderBooking().id,
    tour_id: makeOwnTour().id,
    rating: 2,
    comment: "The guide was late.",
    status: "visible",
    created_at: "2026-12-10T10:00:00Z",
    updated_at: "2026-12-10T10:00:00Z",
    tour: {
      id: makeOwnTour().id,
      title: "Valley of the Kings",
      slug: "valley-of-the-kings",
    },
    traveler: { id: TRAVELER_ID, name: "Mona Hassan", email: "mona@example.com" },
    confirmed: true,
    ...overrides,
  };
}

export function makeRefund(
  overrides: Partial<Schemas["AdminRefundOut"]> = {},
): Schemas["AdminRefundOut"] {
  return {
    id: "f1",
    amount: "6305.50",
    reason: "cancelled",
    status: "due",
    note: null,
    tries: 0,
    problem: null,
    next_try_at: null,
    transaction_id: "2556706",
    gateway_refund_id: null,
    created_at: "2026-12-22T11:00:00Z",
    done_at: null,
    ...overrides,
  };
}

export function makeAdminPayment(
  overrides: Partial<Schemas["AdminPaymentOut"]> = {},
): Schemas["AdminPaymentOut"] {
  return {
    id: "p1",
    state: "paid",
    mode: "test",
    price: "130.00",
    price_currency: "USD",
    amount: "6305.50",
    currency: "EGP",
    rate: "48.50000000",
    rate_day: "2026-12-22",
    commission_percent: 10,
    paid_at: "2026-12-22T10:05:00Z",
    needs_attention: null,
    attempts: [
      {
        id: "a1",
        gateway: "paymob",
        status: "paid",
        gateway_order_id: "4778239",
        gateway_transaction_id: "2556706",
        created_at: "2026-12-22T10:00:00Z",
        finished_at: "2026-12-22T10:05:00Z",
      },
    ],
    refunds: [],
    left: "6305.50",
    ...overrides,
  };
}

export function makeEvent(
  overrides: Partial<Schemas["AuditEventOut"]> = {},
): Schemas["AuditEventOut"] {
  return {
    id: "e1",
    seq: 1,
    actor: { id: ADMIN_ID, name: "Ahmed Admin", email: "admin@example.com" },
    action: "tour.approved",
    entity_type: "tour",
    entity_id: makeOwnTour().id,
    actor_type: "user",
    changes: { status: ["pending_review", "published"] },
    reason: null,
    note: null,
    metadata: null,
    source: "tour-marketplace",
    ip_address: "203.0.113.7",
    request_id: "req_1",
    created_at: "2026-12-13T10:00:00Z",
    ...overrides,
  };
}

export const NOTIFICATION_ID = "01a27000-0000-7000-8000-000000000010";

export function makeDelivery(
  overrides: Partial<Schemas["AdminDeliveryOut"]> = {},
): Schemas["AdminDeliveryOut"] {
  return {
    id: "d1",
    notification_id: NOTIFICATION_ID,
    recipient_id: TRAVELER_ID,
    type: "booking_accepted",
    channel: "email",
    status: "dead",
    skip_reason: null,
    attempts: 6,
    provider: "mailjet",
    last_error_code: "http_500",
    address_masked: "m***@example.com",
    next_attempt_at: null,
    sent_at: null,
    created_at: "2026-12-18T10:00:00Z",
    ...overrides,
  };
}

/**
 * Answers a list, and notes what it was asked for, without the page size. The menu and the
 * dashboard also ask for one item to read the total: that isn't noted.
 */
export function serveList(path: string, answer: (query: URLSearchParams) => object) {
  const asked: string[] = [];
  const handler = http.get(`${API}${path}`, ({ request }) => {
    const query = new URL(request.url).searchParams;
    const counting = query.get("limit") === "1";
    query.delete("limit");
    if (!counting) asked.push(query.toString());
    return HttpResponse.json(answer(query));
  });
  return { asked, handler };
}
