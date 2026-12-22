import { tourPath } from "@/features/tours/paths";

import type { BookingStatus } from "./api";

export function bookPath(tour: { id: string; slug: string }, dateId?: string): string {
  return `${tourPath(tour)}/book${dateId ? `?date=${encodeURIComponent(dateId)}` : ""}`;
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
