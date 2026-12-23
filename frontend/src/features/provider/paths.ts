import type { BookingFilter, TourStatus } from "./api";

export const DASHBOARD = "/provider";
export const PROFILE = "/provider/profile";
export const INSIGHTS = "/provider/insights";
export const EARNINGS = "/provider/earnings";
const PAYOUTS = "/provider/payouts";
export const NEW_TOUR = "/provider/tours/new";

export function ownPayoutsPath(): string {
  return PAYOUTS;
}

export function ownPayoutPath(id: string): string {
  return `${PAYOUTS}/${id}`;
}

export function ownToursPath(status?: TourStatus | null): string {
  return status ? `/provider/tours?status=${status}` : "/provider/tours";
}

export function ownTourPath(id: string): string {
  return `/provider/tours/${id}`;
}

export function ownDatesPath(id: string): string {
  return `${ownTourPath(id)}/dates`;
}

export function providerBookingsPath(filter: Partial<BookingFilter> = {}): string {
  const query = new URLSearchParams();
  for (const name of ["status", "tour", "date"] as const) {
    const value = filter[name];
    if (value) query.set(name, value);
  }
  const text = query.toString();
  return text ? `/provider/bookings?${text}` : "/provider/bookings";
}

export function providerBookingPath(id: string): string {
  return `/provider/bookings/${id}`;
}
