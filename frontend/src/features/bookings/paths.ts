import { tourPath } from "@/features/tours/paths";
import { monthOf } from "@/lib/months";

import type { BookingStatus } from "./api";

/** The month is for the way back, when the date can't be booked any more. */
export function bookPath(
  tour: { id: string; slug: string },
  date: { id: string; date: string },
): string {
  const query = new URLSearchParams({ date: date.id, month: monthOf(date.date) });
  return `${tourPath(tour)}/book?${query.toString()}`;
}

export function bookingsPath(status?: BookingStatus | null): string {
  return status ? `/account/bookings?status=${status}` : "/account/bookings";
}

export function bookingPath(id: string): string {
  return `/account/bookings/${id}`;
}

export function paymentPath(id: string): string {
  return `${bookingPath(id)}/payment`;
}

export function confirmationPath(id: string): string {
  return `${bookingPath(id)}/confirmation`;
}
