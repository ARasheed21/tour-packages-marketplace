import { infiniteQueryOptions, queryOptions } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema";

import { type ApiQuery, toApiQuery, type TourFilters } from "./search";

export type TourCardData = components["schemas"]["TourCardOut"];
export type Tour = components["schemas"]["PublicTourOut"];
export type TourDate = components["schemas"]["PublicTourDateOut"];
export type TourFeature = components["schemas"]["TourFeatureOut"];
export type TourImage = components["schemas"]["TourImageOut"];
export type Review = components["schemas"]["PublicReviewOut"];

export const TOURS_PER_PAGE = 12;
export const REVIEWS_PER_PAGE = 5;

/** Destinations and categories change rarely, so one answer serves a whole visit. */
const CATALOG_STALE_MS = 10 * 60_000;

export function tourSearchQuery(filters: TourFilters) {
  const query = toApiQuery(filters);
  return infiniteQueryOptions({
    queryKey: ["tours", "search", query],
    queryFn: ({ pageParam, signal }) =>
      unwrap(
        api.GET("/api/v1/tours", {
          params: {
            query: { ...query, limit: TOURS_PER_PAGE, ...(pageParam ? { cursor: pageParam } : {}) },
          },
          signal,
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.page.next_cursor,
  });
}

/** A short row of tours, as on the home page. */
export function tourRowQuery(query: ApiQuery & { limit: number }) {
  return queryOptions({
    queryKey: ["tours", "row", query],
    queryFn: async ({ signal }) =>
      (await unwrap(api.GET("/api/v1/tours", { params: { query }, signal }))).items,
  });
}

export function tourQuery(tourId: string) {
  return queryOptions({
    queryKey: ["tours", "detail", tourId],
    queryFn: ({ signal }) =>
      unwrap(api.GET("/api/v1/tours/{tour_id}", { params: { path: { tour_id: tourId } }, signal })),
  });
}

export function tourDatesQuery(tourId: string) {
  return queryOptions({
    queryKey: ["tours", "dates", tourId],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/tours/{tour_id}/dates", { params: { path: { tour_id: tourId } }, signal }),
      ),
  });
}

export function tourReviewsQuery(tourId: string) {
  return infiniteQueryOptions({
    queryKey: ["tours", "reviews", tourId],
    queryFn: ({ pageParam, signal }) =>
      unwrap(
        api.GET("/api/v1/tours/{tour_id}/reviews", {
          params: {
            path: { tour_id: tourId },
            query: { limit: REVIEWS_PER_PAGE, ...(pageParam ? { cursor: pageParam } : {}) },
          },
          signal,
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.page.next_cursor,
  });
}

export const destinationsQuery = queryOptions({
  queryKey: ["catalog", "destinations"],
  queryFn: ({ signal }) => unwrap(api.GET("/api/v1/destinations", { signal })),
  staleTime: CATALOG_STALE_MS,
});

/** What a tour can offer, in the order to show it. */
export const tourFeaturesQuery = queryOptions({
  queryKey: ["catalog", "features"],
  queryFn: ({ signal }) => unwrap(api.GET("/api/v1/tour-features", { signal })),
  staleTime: CATALOG_STALE_MS,
});

export const categoriesQuery = queryOptions({
  queryKey: ["catalog", "categories"],
  queryFn: ({ signal }) => unwrap(api.GET("/api/v1/categories", { signal })),
  staleTime: CATALOG_STALE_MS,
});
