import { NO_FILTERS, type TourFilters, writeFilters } from "./search";

/**
 * The id finds the tour. The slug is for people who read the address. The page opens with the
 * dates of the `month`, or with the `date` (its id) chosen.
 */
export function tourPath(
  tour: { id: string; slug: string },
  at: { month?: string | null; date?: string | null } = {},
): string {
  const params = new URLSearchParams();
  if (at.month) params.set("month", at.month);
  if (at.date) params.set("date", at.date);
  const query = params.toString();
  return `/tours/${tour.id}/${tour.slug}${query ? `?${query}` : ""}`;
}

export function toursPath(filters: Partial<TourFilters> = {}): string {
  const query = writeFilters({ ...NO_FILTERS, ...filters }).toString();
  return query ? `/tours?${query}` : "/tours";
}
