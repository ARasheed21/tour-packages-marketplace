import { NO_FILTERS, type TourFilters, writeFilters } from "./search";

/** The id finds the tour. The slug is for people who read the address. */
export function tourPath(tour: { id: string; slug: string }): string {
  return `/tours/${tour.id}/${tour.slug}`;
}

export function toursPath(filters: Partial<TourFilters> = {}): string {
  const query = writeFilters({ ...NO_FILTERS, ...filters }).toString();
  return query ? `/tours?${query}` : "/tours";
}
