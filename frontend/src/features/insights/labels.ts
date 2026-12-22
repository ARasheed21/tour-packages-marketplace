import { countryName, slugLabel } from "@/lib/format";

/** The steps on the way to a booking request, as in backend/app/analytics_config.py. */
export const STEP: Record<string, { name: string; note?: string }> = {
  tour_viewed: { name: "Looked at a tour" },
  sign_in_asked: { name: "Asked to log in", note: "Only people who weren't logged in yet" },
  booking_form_opened: { name: "Opened the booking form" },
  quote_seen: { name: "Chose a date and group size" },
  booking_sent: { name: "Sent the request" },
};

export const REFUSAL: Record<string, string> = {
  sold_out: "Not enough places left",
  group_too_large: "Group too large for the tour",
  date_closed: "Date closed or already started",
  too_many_requests: "Too many open requests",
  other: "Something else",
};

export const DIMENSION: Record<string, { title: string; name: (value: string) => string }> = {
  channel: {
    title: "Where visits come from",
    name: (value) =>
      ({
        direct: "Typed in, bookmarked or not known",
        search: "Search engines",
        social: "Social media",
        other: "Other websites",
      })[value] ?? value,
  },
  country: { title: "Countries", name: countryName },
  device: {
    title: "Devices",
    name: (value) =>
      ({ phone: "Phones", tablet: "Tablets", computer: "Computers", other: "Others" })[value] ??
      value,
  },
};

export const DEMAND: Record<string, { title: string; none: string; name: typeof slugLabel }> = {
  destination: { title: "Places people looked for", none: "No place chosen", name: slugLabel },
  category: { title: "Categories people looked for", none: "No category chosen", name: slugLabel },
};

export const TOO_FEW = "Not enough visits yet";

export function number(value: number): string {
  return value.toLocaleString("en-US");
}

/** Null when there were too few visits to say. */
export function percent(share: number | null): string | null {
  if (share === null) return null;
  // A few of many are not none.
  return share > 0 && share < 0.01 ? "under 1%" : `${Math.round(share * 100)}%`;
}
