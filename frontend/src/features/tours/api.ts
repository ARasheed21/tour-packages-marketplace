import { infiniteQueryOptions, queryOptions } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema";

import {
  type ApiQuery,
  isSentence,
  type SearchQuery,
  toApiQuery,
  toSearchQuery,
  type TourFilters,
} from "./search";

/** A tour in a list. `not_confirmed` has the wished-for features its provider hasn't answered. */
export type TourCardData = components["schemas"]["TourCardOut"] & { not_confirmed?: string[] };
export type Tour = components["schemas"]["PublicTourOut"];
export type TourDate = components["schemas"]["PublicTourDateOut"];
export type TourFeature = components["schemas"]["TourFeatureOut"];
export type TourImage = components["schemas"]["TourImageOut"];
export type Review = components["schemas"]["PublicReviewOut"];

export const TOURS_PER_PAGE = 12;
export const REVIEWS_PER_PAGE = 5;

/** Destinations and categories change rarely, so one answer serves a whole visit. */
const CATALOG_STALE_MS = 10 * 60_000;

/** What the API made of a sentence. */
export interface SentenceAnswer {
  understood: components["schemas"]["UnderstoodOut"];
  /** Nothing matched well, and these are the nearest. */
  closestOnly: boolean;
}

interface FoundTours {
  items: TourCardData[];
  next: string | null;
  /** Null in the plain list. */
  answer: SentenceAnswer | null;
}

async function listTours(
  query: ApiQuery,
  cursor: string | null,
  signal: AbortSignal,
): Promise<FoundTours> {
  const { items, page } = await unwrap(
    api.GET("/api/v1/tours", {
      params: { query: { ...query, limit: TOURS_PER_PAGE, ...(cursor ? { cursor } : {}) } },
      signal,
    }),
  );
  return { items, next: page.next_cursor ?? null, answer: null };
}

/** All of them at once, best first: at most 50. */
async function askForTours(query: SearchQuery, signal: AbortSignal): Promise<FoundTours> {
  const { items, understood, closest_only } = await unwrap(
    api.GET("/api/v1/search/tours", { params: { query }, signal }),
  );
  return { items, next: null, answer: { understood, closestOnly: closest_only } };
}

/** The tours for these filters. One query for both searches, so the old list stays meanwhile. */
export function tourSearchQuery(filters: TourFilters) {
  const sentence = isSentence(filters) ? toSearchQuery(filters) : null;
  const list = toApiQuery(filters);
  return infiniteQueryOptions({
    queryKey: sentence ? ["tours", "sentence", sentence] : ["tours", "search", list],
    queryFn: ({ pageParam, signal }) =>
      sentence ? askForTours(sentence, signal) : listTours(list, pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next,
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
