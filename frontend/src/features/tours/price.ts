/** What a date costs. The API decides; these only pick the right one of its prices. */

interface Priced {
  price_per_person: string;
  from_price?: string | null;
}
interface PricedDate {
  /** Missing while the API is a version behind. Then every date costs what the tour costs. */
  price_per_person?: string | null;
}

/** What one person pays on the date, or without a price of its own what the tour costs. */
export function priceOf(tour: Priced, date?: PricedDate | null): string {
  return date?.price_per_person ?? tour.price_per_person;
}

/** The lowest price that can be booked, as lists show it. It can be up to an hour old. */
export function listedPrice(tour: Priced): string {
  return tour.from_price ?? tour.price_per_person;
}

export function pricesDiffer(tour: Priced, dates: readonly PricedDate[]): boolean {
  return new Set(dates.map((date) => Number(priceOf(tour, date)))).size > 1;
}

/**
 * The lowest price among the dates with places left, and whether they have different ones. Without
 * such a date, or before the dates are loaded, the price that lists show.
 */
export function bookablePrice(
  tour: Priced,
  dates: readonly (PricedDate & { available_capacity: number })[] = [],
): { price: string; differs: boolean } {
  const open = dates.filter((date) => date.available_capacity > 0);
  const [lowest] = open.map((date) => priceOf(tour, date)).sort((a, b) => Number(a) - Number(b));
  return { price: lowest ?? listedPrice(tour), differs: pricesDiffer(tour, open) };
}
