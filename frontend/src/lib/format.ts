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

const soonDay = new Intl.DateTimeFormat("en-US", {
  weekday: "short",
  month: "short",
  day: "numeric",
  timeZone: "UTC",
});
const DAY_MS = 86_400_000;

/** "Sun, Dec 20" for a day in the next eleven months. Any other day keeps its year. */
export function formatSoonDate(date: string, now = new Date()): string {
  const days = (new Date(date).getTime() - now.getTime()) / DAY_MS;
  // Two days back: the visitor's today can be a day behind, and `date` is the start of its day.
  return days > -2 && days < 330 ? soonDay.format(new Date(date)) : formatDate(date);
}

/** A calendar day that exists, such as "2026-12-20", or null. */
export function readDay(value: string | null): string | null {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const date = new Date(value);
  return !Number.isNaN(date.getTime()) && date.toISOString().startsWith(value) ? value : null;
}

export function nextDay(value: string): string {
  const date = new Date(value);
  date.setUTCDate(date.getUTCDate() + 1);
  return date.toISOString().slice(0, 10);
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

const ago = new Intl.RelativeTimeFormat("en-US");
const plainDay = new Intl.DateTimeFormat("en-US", { dateStyle: "medium" });

/** How long ago something happened: "5 minutes ago". After a week, the visitor's own day. */
export function formatAgo(moment: string, now = new Date()): string {
  const minutes = Math.floor((now.getTime() - new Date(moment).getTime()) / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return ago.format(-minutes, "minute");
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return ago.format(-hours, "hour");
  const days = Math.floor(hours / 24);
  return days < 7 ? ago.format(-days, "day") : plainDay.format(new Date(moment));
}

/** How long until a deadline: "4 hours left". Null once it has passed. */
export function formatTimeLeft(moment: string, now: Date): string | null {
  const minutes = Math.floor((new Date(moment).getTime() - now.getTime()) / 60_000);
  if (minutes < 0) return null;
  if (minutes < 60) return "Under an hour left";
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return hours === 1 ? "1 hour left" : `${hours} hours left`;
  return `${Math.floor(hours / 24)} days left`;
}

/** The parts of a tour date, for a calendar leaf. */
export function dateParts(date: string): { month: string; day: string; year: string } {
  const part = (options: Intl.DateTimeFormatOptions) =>
    new Date(date).toLocaleDateString("en-US", { ...options, timeZone: "UTC" });
  return {
    month: part({ month: "short" }),
    day: part({ day: "numeric" }),
    year: part({ year: "numeric" }),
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

/** "Africa/Cairo" becomes "Cairo", "America/Argentina/Buenos_Aires" becomes "Buenos Aires". */
export function zoneCity(timeZone: string): string {
  if (timeZone === "UTC" || timeZone === "Etc/UTC") return "UTC";
  return (timeZone.split("/").pop() ?? timeZone).replaceAll("_", " ");
}

/** The browser's own time zone, such as "Europe/Berlin". */
export function browserZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
}

function wallClock(moment: string, timeZone: string, withDay: boolean): string {
  return new Date(moment).toLocaleString("en-US", {
    ...(withDay ? { weekday: "short", month: "short", day: "numeric", year: "numeric" } : {}),
    hour: "numeric",
    minute: "2-digit",
    timeZone,
  });
}

/**
 * When a tour starts, on the clock where it happens: "Sun, Dec 20, 2099, 9:00 AM (Cairo time)".
 * Travelers meet the guide there, so the tour's own zone always comes first.
 */
export function formatTourStart(startsAt: string, timeZone: string): string {
  return `${wallClock(startsAt, timeZone, true)} (${zoneCity(timeZone)} time)`;
}

/** Only the hour, on the tour's clock: "9:00 AM (Cairo time)". */
export function formatStartTime(startsAt: string, timeZone: string): string {
  return `${wallClock(startsAt, timeZone, false)} (${zoneCity(timeZone)} time)`;
}

/**
 * The same start on the visitor's clock, "Sun, Dec 20, 2099, 8:00 AM your time",
 * or null when both clocks read the same.
 */
export function formatYourTime(
  startsAt: string,
  timeZone: string,
  viewerZone = browserZone(),
): string | null {
  const yours = wallClock(startsAt, viewerZone, true);
  return yours === wallClock(startsAt, timeZone, true) ? null : `${yours} your time`;
}

/** The bare hour on the tour's clock, "9:00 AM", for lists that name the zone once. */
export function formatClock(startsAt: string, timeZone: string): string {
  return wallClock(startsAt, timeZone, false);
}

/** "America/Argentina/Buenos_Aires" reads "America / Argentina / Buenos Aires". */
export function zoneLabel(zone: string): string {
  return zone.replaceAll("_", " ").replaceAll("/", " / ");
}
