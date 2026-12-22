import { infiniteQueryOptions, type QueryClient, queryOptions } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema";

type Schemas = components["schemas"];
export type Booking = Schemas["BookingOut"];
export type BookingStatus = Schemas["BookingStatus"];
export type BookingInput = Schemas["BookingCreate"];
export type ReviewInput = Schemas["ReviewCreate"];
export type BookingPayment = Schemas["BookingPaymentOut"];
export type BookingRefund = Schemas["BookingRefundOut"];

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
export function createBooking(body: BookingInput, idempotencyKey: string): Promise<Booking> {
  return unwrap(
    api.POST("/api/v1/bookings", {
      params: { header: { "idempotency-key": idempotencyKey } },
      body,
    }),
  );
}

/** `penalty` is the amount the traveler was shown. The API refuses when it isn't right any more. */
export function cancelBooking(id: string, reason: string | null, penalty = "0.00") {
  return unwrap(
    api.POST("/api/v1/bookings/{booking_id}/cancel", {
      params: { path: { booking_id: id } },
      body: { reason, confirmed_penalty: penalty },
    }),
  );
}

function paymentKey(id: string) {
  return ["bookings", "payment", id] as const;
}

/** What an online booking costs, whether it is paid, and what goes back. */
export function paymentQuery(id: string) {
  return queryOptions({
    queryKey: paymentKey(id),
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/bookings/{booking_id}/payment", {
          params: { path: { booking_id: id } },
          signal,
        }),
      ),
    ...FRESH,
  });
}

/**
 * The address of the payment company's page. Asking again gives the same one for a while.
 * `fresh` is for one that doesn't open any more.
 */
export async function startPayment(
  id: string,
  { phone, fresh = false }: { phone?: string; fresh?: boolean },
): Promise<string> {
  const { url } = await unwrap(
    api.POST("/api/v1/bookings/{booking_id}/payment", {
      params: { path: { booking_id: id } },
      body: { fresh, ...(phone ? { phone } : {}) },
    }),
  );
  return url;
}

/** Has the API ask the payment company, for when its message is late. */
export function checkPayment(id: string) {
  return unwrap(
    api.POST("/api/v1/bookings/{booking_id}/payment/check", {
      params: { path: { booking_id: id } },
    }),
  );
}

/** After a check: shows it at once, and loads the booking again, which may be confirmed now. */
export function keepPayment(queryClient: QueryClient, payment: BookingPayment): void {
  queryClient.setQueryData<BookingPayment>(paymentKey(payment.booking_id), payment);
  if (payment.state !== "paid") return;
  void queryClient.invalidateQueries({ queryKey: bookingKey(payment.booking_id) });
  void queryClient.invalidateQueries({ queryKey: ["bookings", "list"] });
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
  void queryClient.invalidateQueries({ queryKey: paymentKey(booking.id) });
  void queryClient.invalidateQueries({ queryKey: ["tours"] });
}
