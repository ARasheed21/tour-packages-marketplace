import { http, HttpResponse } from "msw";

import type { components } from "@/api/schema";

import { FLEXIBLE, FLEXIBLE_POLICY, MODERATE_POLICY } from "./cancellation";
import { API, makeUser, page, signedInAs } from "./handlers";

type Schemas = components["schemas"];
type Profile = Schemas["ProviderProfileOut"];
type OwnTour = Schemas["TourOut"];
type OwnDate = Schemas["TourDateOut"];
type ProviderBooking = Schemas["ProviderBookingOut"];

export const TOUR_ID = "01a26763-cfcd-7502-80a1-227baac96ac5";
export const OWN_BOOKING_ID = "01a26999-1111-7222-8333-444455556666";

export function makeProfile(overrides: Partial<Profile> = {}): Profile {
  return {
    id: "p1",
    business_name: "Nile Trips",
    description: null,
    location: "Luxor, Egypt",
    contact_email: null,
    phone: null,
    logo_url: null,
    approval_status: "approved",
    rejection_reason: null,
    created_at: "2026-12-01T10:00:00Z",
    updated_at: "2026-12-01T10:00:00Z",
    ...overrides,
  };
}

export function makePhoto(id: string): OwnTour["images"][number] {
  const url = `https://photos.test/${id}.jpg`;
  return { id, media_id: `m-${id}`, url, urls: { large: url }, alt_text: null, sort_order: 0 };
}

/** A draft with everything our team needs. */
export function makeOwnTour(overrides: Partial<OwnTour> = {}): OwnTour {
  return {
    id: TOUR_ID,
    title: "Valley of the Kings",
    slug: "valley-of-the-kings",
    status: "draft",
    short_description: "Tombs by daylight.",
    description: "We leave early.",
    category: { id: "c1", name: "Culture", slug: "culture" },
    destination: { id: "d1", name: "Luxor", slug: "luxor", country_code: "EG" },
    duration_days: 1,
    time_zone: "Africa/Cairo",
    default_start_time: "09:00",
    max_group_size: 12,
    meeting_point: "Hotel lobby, 6 am",
    price_per_person: "65.00",
    currency: "USD",
    included_items: ["Lunch"],
    excluded_items: [],
    features: {},
    cancellation_terms: FLEXIBLE,
    images: [makePhoto("a")],
    average_rating: "0.00",
    review_count: 0,
    booking_count: 0,
    is_featured: false,
    rejection_reason: null,
    submitted_at: null,
    published_at: null,
    created_at: "2026-12-01T10:00:00Z",
    updated_at: "2026-12-01T10:00:00Z",
    ...overrides,
  };
}

export function makeOwnDate(overrides: Partial<OwnDate> = {}): OwnDate {
  const capacity = overrides.capacity ?? 12;
  const reserved = overrides.reserved_capacity ?? 3;
  return {
    id: "date-1",
    tour_id: TOUR_ID,
    date: "2099-12-20",
    start_time: "09:00",
    starts_at: "2099-12-20T07:00:00Z",
    ends_at: "2099-12-20T22:00:00Z",
    time_zone: "Africa/Cairo",
    price_per_person: null,
    effective_price: "65.00",
    capacity,
    reserved_capacity: reserved,
    available_capacity: capacity - reserved,
    status: "open",
    ...overrides,
  };
}

type Suggestions = Schemas["TourPriceSuggestionsOut"];
type Suggestion = Schemas["PriceSuggestionOut"];

export function makeSuggestion(overrides: Partial<Suggestion> = {}): Suggestion {
  return {
    id: "s1",
    current_price: "65.00",
    suggested_price: "75.00",
    currency: "USD",
    evidence: "good",
    reasons: [
      { code: "filling_fast", message: "15 of 20 places are sold with 21 days left." },
      { code: "below_similar", message: "Similar tours cost about $90." },
    ],
    expires_at: "2099-12-01T10:00:00Z",
    ...overrides,
  };
}

/** The answer for a tour with one date, `date-1`. */
export function makeSuggestions(
  suggestion: Suggestion | null,
  overrides: Partial<Suggestions> = {},
): Suggestions {
  const none = suggestion ? null : { reason: "no_rule", message: "Nothing to change now." };
  return {
    enabled: true,
    lowest_price: null,
    items: [{ tour_date_id: "date-1", suggestion, none }],
    ...overrides,
  };
}

/** Our team has switched them off. */
export const noSuggestions = http.post(`${API}/provider/tours/${TOUR_ID}/price-suggestions`, () =>
  HttpResponse.json(makeSuggestions(null, { enabled: false, items: [] })),
);

export function makeProviderBooking(overrides: Partial<ProviderBooking> = {}): ProviderBooking {
  return {
    id: OWN_BOOKING_ID,
    status: "pending",
    tour: { id: TOUR_ID, title: "Valley of the Kings", slug: "valley-of-the-kings" },
    tour_date_id: "date-1",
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
    contact_email: null,
    contact_phone: null,
    traveler_note: null,
    expired_reason: null,
    completed_at: null,
    completed_by: null,
    completion_held: false,
    auto_complete_at: "2099-12-24T22:00:00Z",
    provider_note: null,
    cancelled_at: null,
    cancellation_reason: null,
    cancellation_terms: FLEXIBLE,
    free_cancellation: false,
    cancelled_by: null,
    penalty_percent: null,
    penalty_amount: null,
    created_at: "2026-12-13T10:00:00Z",
    updated_at: "2026-12-13T10:00:00Z",
    payment_required: false,
    payment_due_at: null,
    answer_due_at: "2099-12-15T10:00:00Z",
    ...overrides,
  };
}

/** Signed in as a provider whose business is in the state given. The test can change it. */
export function asProvider(overrides: Partial<Profile> = {}) {
  const state = { profile: makeProfile(overrides) };
  const { id, business_name, approval_status } = state.profile;
  const user = makeUser({
    role: "provider",
    provider: { id, business_name, approval_status },
  });
  return {
    state,
    handlers: [
      ...signedInAs(user),
      http.get(`${API}/provider/profile`, () => HttpResponse.json(state.profile)),
      // For the number in the menu. Bookings of a test come before these handlers.
      http.get(`${API}/provider/bookings`, () => HttpResponse.json(page([]))),
    ],
  };
}

/** A provider without any tours or bookings. */
export const nothingSold = [
  http.get(`${API}/provider/tours`, () => HttpResponse.json(page([]))),
  http.get(`${API}/provider/bookings`, () => HttpResponse.json(page([]))),
];

export const catalog = [
  http.get(`${API}/cancellation-policies`, () =>
    HttpResponse.json([FLEXIBLE_POLICY, MODERATE_POLICY]),
  ),
  http.get(`${API}/categories`, () =>
    HttpResponse.json([
      { id: "c1", name: "Culture", slug: "culture", description: null, status: "active" },
      { id: "c2", name: "Desert", slug: "desert", description: null, status: "active" },
    ]),
  ),
  http.get(`${API}/destinations`, () =>
    HttpResponse.json([
      {
        id: "d1",
        name: "Luxor",
        slug: "luxor",
        country_code: "EG",
        description: null,
        status: "active",
      },
    ]),
  ),
];

type Balance = Schemas["BalanceOut"];
type Earning = Schemas["ProviderEarningOut"];

export function makeBalance(overrides: Partial<Balance> = {}): Balance {
  return {
    mode: "live",
    currency: "EGP",
    upcoming: "0.00",
    waiting: "0.00",
    on_hold: "0.00",
    ready: "0.00",
    paid_out: "0.00",
    next_ready_at: null,
    wait_days: 14,
    payout_details: null,
    can_save_details: true,
    ...overrides,
  };
}

export function makeEarning(overrides: Partial<Earning> = {}): Earning {
  return {
    id: "e1",
    state: "waiting",
    paid: "5000.00",
    kept: "5000.00",
    commission: "500.00",
    share: "4500.00",
    left: "4500.00",
    currency: "EGP",
    closed_at: "2026-12-20T10:00:00Z",
    ready_at: "2027-01-03T10:00:00Z",
    booking_id: OWN_BOOKING_ID,
    outcome: "completed",
    contact_name: "Mona Hassan",
    tour_title: "Valley of the Kings",
    ...overrides,
  };
}
