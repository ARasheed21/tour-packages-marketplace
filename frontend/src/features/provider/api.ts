import { infiniteQueryOptions, type QueryClient, queryOptions } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema";
import type { BookingStatus } from "@/features/bookings/api";
import { stopLoading } from "@/lib/query";

type Schemas = components["schemas"];
export type Profile = Schemas["ProviderProfileOut"];
export type ProfileInput = Schemas["ProviderProfileUpdate"];
export type OwnTour = Schemas["TourOut"];
export type TourStatus = Schemas["TourStatus"];
export type TourInput = Schemas["TourUpdate"];
export type OwnDate = Schemas["TourDateOut"];
export type OwnDateInput = Schemas["TourDateUpdate"];
export type DatePrice = Schemas["DatePriceOut"];
export type DismissReason = Schemas["DismissReason"];
export type ProviderBooking = Schemas["ProviderBookingOut"];

const PER_PAGE = 10;
/** The most the API returns at once. */
const MOST = 100;

/** Travelers and our team change these at any time, so coming back to the tab asks again. */
const FRESH = { refetchOnWindowFocus: true } as const;

// --- business profile ---------------------------------------------------------------

export const profileQuery = queryOptions({
  queryKey: ["provider", "profile"],
  queryFn: ({ signal }) => unwrap(api.GET("/api/v1/provider/profile", { signal })),
  ...FRESH,
});

export function updateProfile(body: ProfileInput) {
  return unwrap(api.PATCH("/api/v1/provider/profile", { body }));
}

export function resubmitProfile() {
  return unwrap(api.POST("/api/v1/provider/profile/resubmit"));
}

export function keepProfile(queryClient: QueryClient, profile: Profile): void {
  stopLoading(queryClient, profileQuery.queryKey);
  queryClient.setQueryData(profileQuery.queryKey, profile);
  // Tour pages show the business name.
  void queryClient.invalidateQueries({ queryKey: ["tours"] });
}

// --- tours --------------------------------------------------------------------------

export function ownToursQuery(status: TourStatus | null) {
  return infiniteQueryOptions({
    queryKey: ["provider", "tours", "list", status],
    queryFn: ({ pageParam, signal }) =>
      unwrap(
        api.GET("/api/v1/provider/tours", {
          params: {
            query: {
              limit: PER_PAGE,
              ...(status ? { status } : {}),
              ...(pageParam ? { cursor: pageParam } : {}),
            },
          },
          signal,
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.page.next_cursor,
    ...FRESH,
  });
}

export function ownTourQuery(id: string) {
  return queryOptions({
    queryKey: ["provider", "tours", "detail", id],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/provider/tours/{tour_id}", { params: { path: { tour_id: id } }, signal }),
      ),
    ...FRESH,
  });
}

export function createTour(title: string) {
  return unwrap(api.POST("/api/v1/provider/tours", { body: { title } as Schemas["TourCreate"] }));
}

export function updateTour(id: string, body: TourInput) {
  return unwrap(
    api.PATCH("/api/v1/provider/tours/{tour_id}", { params: { path: { tour_id: id } }, body }),
  );
}

export function deleteTour(id: string) {
  return unwrap(
    api.DELETE("/api/v1/provider/tours/{tour_id}", { params: { path: { tour_id: id } } }),
  );
}

export function submitTour(id: string) {
  return unwrap(
    api.POST("/api/v1/provider/tours/{tour_id}/submit-review", {
      params: { path: { tour_id: id } },
    }),
  );
}

export function unpublishTour(id: string) {
  return unwrap(
    api.POST("/api/v1/provider/tours/{tour_id}/unpublish", { params: { path: { tour_id: id } } }),
  );
}

/** After a change: shows it at once, and has the lists and the public pages loaded again. */
export function keepTour(queryClient: QueryClient, tour: OwnTour): void {
  stopLoading(queryClient, ownTourQuery(tour.id).queryKey);
  queryClient.setQueryData(ownTourQuery(tour.id).queryKey, tour);
  forgetTourLists(queryClient);
}

export function forgetTourLists(queryClient: QueryClient): void {
  void queryClient.invalidateQueries({ queryKey: ["provider", "tours", "list"] });
  void queryClient.invalidateQueries({ queryKey: ["tours"] });
  void forgetSuggestions(queryClient);
}

/** The policies our team offers, the default first. */
export const policiesQuery = queryOptions({
  queryKey: ["provider", "cancellation-policies"],
  queryFn: ({ signal }) => unwrap(api.GET("/api/v1/cancellation-policies", { signal })),
  ...FRESH,
});

/** For new bookings only. Works while the tour is live, without a new approval. */
export function choosePolicy(tourId: string, policyId: string) {
  return unwrap(
    api.PUT("/api/v1/provider/tours/{tour_id}/cancellation-policy", {
      params: { path: { tour_id: tourId } },
      body: { policy_id: policyId },
    }),
  );
}

/** The same for the price. Dates with a price of their own keep it. */
export function setPrice(tourId: string, price: string) {
  return unwrap(
    api.PUT("/api/v1/provider/tours/{tour_id}/price", {
      params: { path: { tour_id: tourId } },
      body: { price_per_person: price },
    }),
  );
}

/** The same for the features. Changes only the given answers; null takes one back. */
export function setFeatures(tourId: string, answers: Record<string, boolean | null>) {
  return unwrap(
    api.PATCH("/api/v1/provider/tours/{tour_id}/features", {
      params: { path: { tour_id: tourId } },
      body: { answers },
    }),
  );
}

// --- photos -------------------------------------------------------------------------

/** Adds a photo that was uploaded and processed (features/media) to the tour. */
export function addPhoto(tourId: string, mediaId: string, altText: string | null = null) {
  return unwrap(
    api.POST("/api/v1/provider/tours/{tour_id}/images", {
      params: { path: { tour_id: tourId } },
      body: { media_id: mediaId, alt_text: altText },
    }),
  );
}

export function orderPhotos(tourId: string, imageIds: string[]) {
  return unwrap(
    api.PATCH("/api/v1/provider/tours/{tour_id}/images/order", {
      params: { path: { tour_id: tourId } },
      body: { image_ids: imageIds },
    }),
  );
}

export function deletePhoto(tourId: string, imageId: string) {
  return unwrap(
    api.DELETE("/api/v1/provider/tours/{tour_id}/images/{image_id}", {
      params: { path: { tour_id: tourId, image_id: imageId } },
    }),
  );
}

// --- dates --------------------------------------------------------------------------

export function ownDatesQuery(tourId: string) {
  return queryOptions({
    queryKey: ["provider", "tours", "dates", tourId],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/provider/tours/{tour_id}/dates", {
          params: { path: { tour_id: tourId } },
          signal,
        }),
      ),
    ...FRESH,
  });
}

export function addDate(tourId: string, body: Schemas["TourDateCreate"]) {
  return unwrap(
    api.POST("/api/v1/provider/tours/{tour_id}/dates", {
      params: { path: { tour_id: tourId } },
      body,
    }),
  );
}

export function updateDate(id: string, body: OwnDateInput) {
  return unwrap(
    api.PATCH("/api/v1/provider/tour-dates/{tour_date_id}", {
      params: { path: { tour_date_id: id } },
      body,
    }),
  );
}

// --- price suggestions --------------------------------------------------------------

const SUGGESTIONS = ["provider", "tours", "suggestions"];

/** For a live tour. Asking changes no price, though the API saves what it suggested. */
export function suggestionsQuery(tourId: string) {
  return queryOptions({
    queryKey: [...SUGGESTIONS, tourId],
    queryFn: ({ signal }) =>
      unwrap(
        api.POST("/api/v1/provider/tours/{tour_id}/price-suggestions", {
          params: { path: { tour_id: tourId } },
          signal,
        }),
      ),
    ...FRESH,
  });
}

/** Has them made again. Done when the ones on the page are new. */
export function forgetSuggestions(queryClient: QueryClient): Promise<void> {
  return queryClient.invalidateQueries({ queryKey: SUGGESTIONS });
}

/** Gives the date the suggested price. */
export function applySuggestion(id: string) {
  return unwrap(
    api.POST("/api/v1/provider/price-suggestions/{suggestion_id}/use", {
      params: { path: { suggestion_id: id } },
    }),
  );
}

export function dismissSuggestion(id: string, reason: DismissReason | null) {
  return unwrap(
    api.POST("/api/v1/provider/price-suggestions/{suggestion_id}/dismiss", {
      params: { path: { suggestion_id: id } },
      body: { reason },
    }),
  );
}

export function setLowestPrice(tourId: string, price: string | null) {
  return unwrap(
    api.PUT("/api/v1/provider/tours/{tour_id}/lowest-price", {
      params: { path: { tour_id: tourId } },
      body: { lowest_price: price },
    }),
  );
}

// --- bookings -----------------------------------------------------------------------

export interface BookingFilter {
  status: BookingStatus | null;
  tour: string | null;
  /** One calendar day, such as "2026-12-20". */
  date: string | null;
}

export function providerBookingsQuery({ status, tour, date }: BookingFilter) {
  return infiniteQueryOptions({
    queryKey: ["provider", "bookings", "list", status, tour, date],
    queryFn: ({ pageParam, signal }) =>
      unwrap(
        api.GET("/api/v1/provider/bookings", {
          params: {
            query: {
              limit: PER_PAGE,
              ...(status ? { status } : {}),
              ...(tour ? { tour_id: tour } : {}),
              ...(date ? { date_from: date, date_to: date } : {}),
              ...(pageParam ? { cursor: pageParam } : {}),
            },
          },
          signal,
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.page.next_cursor,
    ...FRESH,
  });
}

/**
 * All bookings of one status, for the dashboard, which sorts them. The API returns the newest
 * requests first, so the most urgent ones can be on the last page. `dates` are the first and the
 * last day, included.
 */
export function bookingAgendaQuery(
  status: BookingStatus,
  dates: { date_from?: string; date_to?: string } = {},
) {
  return queryOptions({
    queryKey: ["provider", "bookings", "agenda", status, dates],
    queryFn: async ({ signal }) => {
      const bookings: ProviderBooking[] = [];
      let cursor: string | null = null;
      do {
        const { items, page }: { items: ProviderBooking[]; page: { next_cursor: string | null } } =
          await unwrap(
            api.GET("/api/v1/provider/bookings", {
              params: { query: { limit: MOST, status, ...dates, ...(cursor ? { cursor } : {}) } },
              signal,
            }),
          );
        bookings.push(...items);
        cursor = page.next_cursor;
      } while (cursor);
      return bookings;
    },
    ...FRESH,
  });
}

export function providerBookingQuery(id: string) {
  return queryOptions({
    queryKey: ["provider", "bookings", "detail", id],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/provider/bookings/{booking_id}", {
          params: { path: { booking_id: id } },
          signal,
        }),
      ),
    ...FRESH,
  });
}

export function acceptBooking(id: string, note: string | null) {
  return unwrap(
    api.POST("/api/v1/provider/bookings/{booking_id}/accept", {
      params: { path: { booking_id: id } },
      body: { note },
    }),
  );
}

export function rejectBooking(id: string, note: string) {
  return unwrap(
    api.POST("/api/v1/provider/bookings/{booking_id}/reject", {
      params: { path: { booking_id: id } },
      body: { note },
    }),
  );
}

export function cancelProviderBooking(id: string, reason: string) {
  return unwrap(
    api.POST("/api/v1/provider/bookings/{booking_id}/cancel", {
      params: { path: { booking_id: id } },
      body: { reason },
    }),
  );
}

export function completeBooking(id: string) {
  return unwrap(
    api.POST("/api/v1/provider/bookings/{booking_id}/complete", {
      params: { path: { booking_id: id } },
    }),
  );
}

export function markNoShow(id: string) {
  return unwrap(
    api.POST("/api/v1/provider/bookings/{booking_id}/no-show", {
      params: { path: { booking_id: id } },
    }),
  );
}

/** After an answer: shows it at once. The lists and the places of the dates changed with it. */
export function keepProviderBooking(queryClient: QueryClient, booking: ProviderBooking): void {
  stopLoading(queryClient, providerBookingQuery(booking.id).queryKey);
  queryClient.setQueryData(providerBookingQuery(booking.id).queryKey, booking);
  void queryClient.invalidateQueries({ queryKey: ["provider", "bookings", "list"] });
  void queryClient.invalidateQueries({ queryKey: ["provider", "bookings", "agenda"] });
  void queryClient.invalidateQueries({ queryKey: ["provider", "earnings"] });
  void queryClient.invalidateQueries({ queryKey: ["provider", "tours", "dates"] });
  void forgetSuggestions(queryClient); // they count accepted bookings
  void queryClient.invalidateQueries({ queryKey: ["tours"] });
}
