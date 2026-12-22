import { infiniteQueryOptions, type QueryClient, queryOptions } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema";

type Schemas = components["schemas"];
export type Booking = Schemas["BookingOut"];
export type BookingStatus = Schemas["BookingStatus"];
export type BookingInput = Schemas["BookingCreate"];
export type ReviewInput = Schemas["ReviewCreate"];

export const BOOKINGS_PER_PAGE = 10;

/** The provider may answer at any time, so coming back to the tab asks again. */
const FRESH = { refetchOnWindowFocus: true } as const;

export function bookingsQuery(status: BookingStatus | null) {
  return infiniteQueryOptions({
    queryKey: ["bookings", "list", status],
    queryFn: ({ pageParam, signal }) =>
      unwrap(
        api.GET("/api/v1/me/bookings", {
          params: {
            query: {
              limit: BOOKINGS_PER_PAGE,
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

function bookingKey(id: string) {
  return ["bookings", "detail", id] as const;
}

export function bookingQuery(id: string) {
  return queryOptions({
    queryKey: bookingKey(id),
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/bookings/{booking_id}", { params: { path: { booking_id: id } }, signal }),
      ),
    ...FRESH,
  });
}

/** Sending the same booking again with the same key returns the first one, not a second. */
export function createBooking(body: BookingInput, idempotencyKey: string) {
  return unwrap(
    api.POST("/api/v1/bookings", {
      params: { header: { "idempotency-key": idempotencyKey } },
      body,
    }),
  );
}

type CancelInput = Schemas["BookingCancel"];

/** `penalty` is the amount the traveler was shown. The API refuses when it isn't right any more. */
export function cancelBooking(id: string, reason: string | null, penalty?: string) {
  return unwrap(
    api.POST("/api/v1/bookings/{booking_id}/cancel", {
      params: { path: { booking_id: id } },
      // An API from before there were penalties refuses a field it doesn't know.
      body: {
        reason,
        ...(penalty === undefined ? {} : { confirmed_penalty: penalty }),
      } as CancelInput,
    }),
  );
}

export function reportProblem(id: string, note: string) {
  return unwrap(
    api.POST("/api/v1/bookings/{booking_id}/report-problem", {
      params: { path: { booking_id: id } },
      body: { note },
    }),
  );
}

export function reviewBooking(id: string, body: ReviewInput) {
  return unwrap(
    api.POST("/api/v1/bookings/{booking_id}/reviews", {
      params: { path: { booking_id: id } },
      body,
    }),
  );
}

/** After a change: shows it at once, and has the lists and the tour's places loaded again. */
export function keepBooking(queryClient: QueryClient, booking: Booking): void {
  queryClient.setQueryData<Booking>(bookingKey(booking.id), booking);
  void queryClient.invalidateQueries({ queryKey: ["bookings", "list"] });
  void queryClient.invalidateQueries({ queryKey: ["tours"] });
}
