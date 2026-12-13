const prices = new Map<string, Intl.NumberFormat>();

/** The API sends money as text ("65.00"), so no cent is lost on the way. "$65", "$1,250.50". */
export function formatPrice(amount: string, currency: string): string {
  let format = prices.get(currency);
  if (!format) {
    format = new Intl.NumberFormat("en-US", {
      style: "currency",
      currency,
      trailingZeroDisplay: "stripIfInteger",
    });
    prices.set(currency, format);
  }
  return format.format(Number(amount));
}

/* Tour dates are calendar days. Without UTC a visitor in America would see the day before. */
const day = new Intl.DateTimeFormat("en-US", {
  weekday: "short",
  month: "short",
  day: "numeric",
  year: "numeric",
  timeZone: "UTC",
});
const month = new Intl.DateTimeFormat("en-US", { month: "long", year: "numeric", timeZone: "UTC" });

export function formatDate(date: string): string {
  return day.format(new Date(date));
}

/**
 * A moment such as a deadline, in the visitor's own time with the zone named:
 * "Dec 19, 2026, 2:00 AM GMT+2".
 */
export function formatMoment(moment: string, timeZone?: string): string {
  return new Date(moment).toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
    ...(timeZone ? { timeZone } : {}),
  });
}

/** The parts of a tour date, for a calendar leaf. */
export function dateParts(date: string): { weekday: string; month: string; day: string } {
  const part = (options: Intl.DateTimeFormatOptions) =>
    new Date(date).toLocaleDateString("en-US", { ...options, timeZone: "UTC" });
  return {
    weekday: part({ weekday: "short" }),
    month: part({ month: "short" }),
    day: part({ day: "numeric" }),
  };
}

/** Price times people. Counted in cents, because 0.1 + 0.2 is not 0.3 in JavaScript. */
export function totalPrice(amount: string, people: number): string {
  return ((Math.round(Number(amount) * 100) * people) / 100).toFixed(2);
}

export function formatTravelers(count: number): string {
  return count === 1 ? "1 traveler" : `${count} travelers`;
}

export function formatMonth(date: string): string {
  return month.format(new Date(date));
}

export function formatDays(days: number): string {
  return days === 1 ? "1 day" : `${days} days`;
}

export function formatPlaces(places: number): string {
  if (places <= 0) return "Sold out";
  return places === 1 ? "1 place left" : `${places} places left`;
}

const regions = new Intl.DisplayNames(["en"], { type: "region" });

/** "EG" becomes "Egypt". A code the browser doesn't know stays as it is. */
export function countryName(code: string): string {
  try {
    return regions.of(code) ?? code;
  } catch {
    return code;
  }
}

/** "siwa-oasis" becomes "Siwa oasis": a readable name while the real one is unknown. */
export function slugLabel(slug: string): string {
  const words = slug.replaceAll("-", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}
