import type { components } from "@/api/schema";

import { FLEXIBLE } from "./cancellation";

type Booking = components["schemas"]["BookingOut"];

export const BOOKING_ID = "01a26999-1111-7222-8333-444455556666";

/** A request that waits for an answer, for a trip in the far future. */
export function makeBooking(overrides: Partial<Booking> = {}): Booking {
  return {
    id: BOOKING_ID,
    status: "pending",
    tour: {
      id: "01a26763-cfcd-7502-80a1-227baac96ac5",
      title: "Valley of the Kings Day Tour",
      slug: "valley-of-the-kings-day-tour-124a5a",
    },
    tour_date_id: "a",
    date: "2099-12-20",
    start_time: "09:00",
    starts_at: "2099-12-20T07:00:00Z",
    ends_at: "2099-12-20T22:00:00Z",
    time_zone: "Africa/Cairo",
    number_of_travelers: 2,
    unit_price: "65.00",
    total_price: "130.00",
    currency: "USD",
    contact_name: "Mona Hassan",
    contact_email: "mona@example.com",
    contact_phone: null,
    traveler_note: null,
    provider_note: null,
    cancelled_at: null,
    cancellation_reason: null,
    expired_reason: null,
    completed_at: null,
    completed_by: null,
    completion_held: false,
    auto_complete_at: "2099-12-24T22:00:00Z",
    completion_hold_note: null,
    created_at: "2026-12-13T10:00:00Z",
    updated_at: "2026-12-13T10:00:00Z",
    provider: { id: "p1", business_name: "Nile Adventures", contact_email: null, phone: null },
    review: null,
    cancellation_terms: FLEXIBLE,
    free_cancellation: false,
    cancelled_by: null,
    penalty_percent: null,
    penalty_amount: null,
    cancellation_now: {
      penalty_percent: 0,
      penalty_amount: "0.00",
      applies_until: "2099-12-19T07:00:00Z",
    },
    payment_required: false,
    payment_due_at: null,
    answer_due_at: "2026-12-15T10:00:00Z",
    ...overrides,
  };
}
