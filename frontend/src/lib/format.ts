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
