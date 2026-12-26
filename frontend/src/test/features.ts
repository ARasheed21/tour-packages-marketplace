import { http, HttpResponse } from "msw";

import type { TourFeature } from "@/features/tours/api";

import { API } from "./handlers";

/** Some of the features, as the API lists them. */
export const FEATURES: TourFeature[] = [
  { key: "hotel_pickup", label: "Hotel pickup", group: "transport" },
  { key: "airport_pickup", label: "Airport pickup", group: "transport" },
  { key: "pets_allowed", label: "Pets allowed", group: "audience" },
  { key: "private_tour", label: "Private tour", group: "guide" },
];

export const tourFeatures = http.get(`${API}/tour-features`, () => HttpResponse.json(FEATURES));
