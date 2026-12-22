import type { components } from "@/api/schema";
import { formatPrice, formatTourStart } from "@/lib/format";

export type CancellationTerms = components["schemas"]["CancellationTermsOut"];
/** The policy itself, as admins keep it and providers choose it. */
export type CancellationPolicy = components["schemas"]["CancellationPolicyOut"];

/** When a tour starts, and on which clock people read it. */
export interface Departure {
  startsAt: string;
  timeZone: string;
}

export interface Period {
  /** "Until Sat, Feb 13, 2027, 9:00 AM (Cairo time)". */
  when: string;
  percent: number;
  /** Its last moment has passed. */
  over: boolean;
}

const HOUR = 3_600_000;

function hoursText(hours: number): string {
  if (hours >= 48 && hours % 24 === 0) return `${hours / 24} days`;
  return hours === 1 ? "1 hour" : `${hours} hours`;
}

/** The rules as a traveler reads them, from the earliest to the start of the tour. */
export function periods(
  { rules }: Pick<CancellationTerms, "rules">,
  departure?: Departure,
  now?: Date,
): Period[] {
  return [...rules]
    .sort((a, b) => b.min_hours_before - a.min_hours_before)
    .filter((rule, index, all) => rule.penalty_percent !== all[index + 1]?.penalty_percent)
    .map(({ min_hours_before: hours, penalty_percent: percent }, index) => {
      const last = departure ? new Date(departure.startsAt).getTime() - hours * HOUR : null;
      const until =
        hours === 0
          ? "until the start"
          : departure && last !== null
            ? `until ${formatTourStart(new Date(last).toISOString(), departure.timeZone)}`
            : `up to ${hoursText(hours)} before the start`;
      return {
        when: index === 0 ? until.replace("u", "U") : `After that, ${until}`,
        percent,
        over: last !== null && now !== undefined && now.getTime() > last,
      };
    });
}

/** What the API would take for it: counted in cents, and half a cent goes up. */
export function penaltyFor(total: string, percent: number): string {
  return (Math.round((Math.round(Number(total) * 100) * percent) / 100) / 100).toFixed(2);
}

export interface Penalty {
  penalty_percent: number;
  penalty_amount: string;
}

/** "$200 (50%)". */
export function formatPenalty(penalty: Penalty, currency: string): string {
  return `${formatPrice(penalty.penalty_amount, currency)} (${penalty.penalty_percent}%)`;
}

/** `paidOnline`: the traveler paid on this website, so the penalty comes out of that money. */
export function penaltyText(penalty: Penalty, currency: string, paidOnline = false): string {
  const money = !paidOnline
    ? "Nothing is charged on this website."
    : penalty.penalty_percent === 100
      ? "It is kept from your payment."
      : "It is kept from your payment, and our team returns the rest to you.";
  return `Penalty under this policy: ${formatPenalty(penalty, currency)}. ${money}`;
}

interface Recorded {
  penalty_percent?: number | null;
  penalty_amount?: string | null;
}

/** The penalty that was saved with a booking. Null when none was, such as on old bookings. */
export function recordedPenalty({ penalty_percent, penalty_amount }: Recorded): Penalty | null {
  return penalty_percent == null || penalty_amount == null
    ? null
    : { penalty_percent, penalty_amount };
}

/** The same for a row of details: "None" when it was free. */
export function penaltyDetail(booking: Recorded & { currency: string }): string | null {
  const penalty = recordedPenalty(booking);
  if (!penalty) return null;
  return penalty.penalty_percent === 0 ? "None" : formatPenalty(penalty, booking.currency);
}

/** Who cancelled, for the provider and for our team. */
export const CANCELLED_BY: Record<string, string> = {
  traveler: "The traveler",
  provider: "The provider",
  admin: "Our team",
  system: "The platform",
};
