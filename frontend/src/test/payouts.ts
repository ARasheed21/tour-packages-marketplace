import type { components } from "@/api/schema";

import { PROVIDER_ID } from "./admin";
import { OWN_BOOKING_ID } from "./provider";

type Schemas = components["schemas"];

export const PAYOUT_ID = "01a28000-0000-7000-8000-000000000001";

export function makeReceiptLine(
  overrides: Partial<Schemas["ReceiptLineOut"]> = {},
): Schemas["ReceiptLineOut"] {
  return {
    booking_id: OWN_BOOKING_ID,
    tour_title: "Valley of the Kings",
    tour_date: "2026-12-20",
    outcome: "completed",
    correction: false,
    kept: "5000.00",
    commission: "500.00",
    share: "4500.00",
    ...overrides,
  };
}

/** A receipt that was sent and waits for the provider's answer. */
export function makeReceipt(overrides: Partial<Schemas["ReceiptOut"]> = {}): Schemas["ReceiptOut"] {
  return {
    id: PAYOUT_ID,
    number: "PO-2027-0001",
    status: "issued",
    mode: "live",
    currency: "EGP",
    total: "4500.00",
    payer_name: "Tour Packages",
    provider_name: "Nile Trips",
    account_last4: "0002",
    issued_at: "2027-01-05T10:00:00Z",
    transfer_date: "2027-01-05",
    bank_reference: "TT-77",
    lines: [makeReceiptLine()],
    proof: null,
    answered_at: null,
    problem_note: null,
    solved_at: null,
    solved_note: null,
    cancelled_at: null,
    cancel_reason: null,
    ...overrides,
  };
}

export function makeAdminPayout(
  overrides: Partial<Schemas["AdminPayoutOut"]> = {},
): Schemas["AdminPayoutOut"] {
  return {
    ...makeReceipt(),
    provider_id: PROVIDER_ID,
    created_at: "2027-01-05T09:00:00Z",
    stale: false,
    change: null,
    ...overrides,
  };
}

/** The same before the transfer. */
export function makeDraft(
  overrides: Partial<Schemas["AdminPayoutOut"]> = {},
): Schemas["AdminPayoutOut"] {
  return makeAdminPayout({
    number: null,
    status: "draft",
    issued_at: null,
    transfer_date: null,
    bank_reference: null,
    ...overrides,
  });
}

export function makePayoutRow(overrides: Partial<Schemas["PayoutRow"]> = {}): Schemas["PayoutRow"] {
  return {
    id: PAYOUT_ID,
    number: "PO-2027-0001",
    status: "issued",
    mode: "live",
    total: "4500.00",
    currency: "EGP",
    bookings: 1,
    provider_name: "Nile Trips",
    created_at: "2027-01-05T09:00:00Z",
    issued_at: "2027-01-05T10:00:00Z",
    transfer_date: "2027-01-05",
    stale: false,
    ...overrides,
  };
}
