import type { components } from "@/api/schema";

import { FLEXIBLE } from "./cancellation";

type Schemas = components["schemas"];

export const LUXOR = { id: "d1", name: "Luxor", slug: "luxor", country_code: "EG" };
export const CITY_TOURS = { id: "c1", name: "City Tours", slug: "city-tours" };

export function makeCard(overrides: Partial<Schemas["TourCardOut"]> = {}): Schemas["TourCardOut"] {
  return {
    id: "01a26763-cfcd-7502-80a1-227baac96ac5",
    title: "Valley of the Kings Day Tour",
    slug: "valley-of-the-kings-day-tour-124a5a",
    short_description: "Tombs of the pharaohs with a local guide.",
    category: CITY_TOURS,
    destination: LUXOR,
    provider: { id: "p1", business_name: "Nile Adventures" },
    cover_image: {
      id: "i1",
      media_id: "m-i1",
      url: "https://images.example/1.webp",
      urls: { large: "https://images.example/1.webp" },
      alt_text: null,
      sort_order: 0,
    },
    duration_days: 1,
    price_per_person: "65.00",
    currency: "USD",
    average_rating: "4.80",
    review_count: 12,
    is_featured: false,
    published_at: "2026-12-11T23:15:24Z",
    ...overrides,
  };
}

export function makeTour(
  overrides: Partial<Schemas["PublicTourOut"]> = {},
): Schemas["PublicTourOut"] {
  const card = makeCard();
  return {
    ...card,
    description: "Start at sunrise.\n\nVisit three tombs.",
    provider: {
      ...card.provider,
      description: "Family business.",
      location: "Luxor",
      logo_url: null,
    },
    images: [
      {
        id: "i1",
        media_id: "m-i1",
        url: "https://images.example/1.webp",
        urls: { large: "https://images.example/1.webp" },
        alt_text: "Tomb entrance",
        sort_order: 0,
      },
      {
        id: "i2",
        media_id: "m-i2",
        url: "https://images.example/2.webp",
        urls: { large: "https://images.example/2.webp" },
        alt_text: null,
        sort_order: 1,
      },
    ],
    max_group_size: 12,
    time_zone: "Africa/Cairo",
    meeting_point: "Luxor main square",
    included_items: ["Local guide"],
    excluded_items: ["Tips"],
    cancellation_policy: null,
    cancellation_terms: FLEXIBLE,
    ...overrides,
  };
}

/** Catalog entries as the lists return them. */
export const DESTINATIONS = [{ ...LUXOR, description: null, status: "active" as const }];
export const CATEGORIES = [{ ...CITY_TOURS, description: null, status: "active" as const }];
