import { useCallback, useEffect, useRef } from "react";

import { ApiError } from "@/api/errors";
import { useTrack } from "@/analytics/AnalyticsContext";
import type { RefusalReason } from "@/analytics/events";
import type { Tour, TourDate } from "@/features/tours/api";
import { priceOf } from "@/features/tours/price";

/** Passing through dates or numbers on the way to the right one is not a choice yet. */
export const CHOSEN_AFTER_MS = 2_000;

/**
 * Counts each date and group a traveler saw the price of, once it stays unchanged for a moment.
 * Returns a function for those who don't wait that long: whoever sends a request has chosen.
 */
export function useQuoteSeen(tour: Tour, date: TourDate | null, group: number | null) {
  const track = useTrack();
  const counted = useRef(new Set<string>());
  const subjectId = tour.id;
  const dateId = date?.id ?? null;
  const price = priceOf(tour, date);

  const quoteSeen = useCallback(
    (item_id: string, group: number) => {
      const key = `${item_id} ${group}`;
      if (counted.current.has(key)) return;
      counted.current.add(key);
      track({ name: "quote_seen", subjectId, props: { item_id, group, price } });
    },
    [track, subjectId, price],
  );

  useEffect(() => {
    if (dateId === null || group === null) return;
    const timer = setTimeout(() => quoteSeen(dateId, group), CHOSEN_AFTER_MS);
    return () => clearTimeout(timer);
  }, [quoteSeen, dateId, group]);

  return quoteSeen;
}

/** Why the API said no, or null when it didn't: no answer, or an earlier try that did arrive. */
export function refusalReason(error: unknown): RefusalReason | null {
  if (!(error instanceof ApiError) || error.status === 0 || error.status >= 500) return null;
  switch (error.code) {
    case "IDEMPOTENCY_CONFLICT":
      return null;
    case "INSUFFICIENT_CAPACITY":
      return "sold_out";
    case "GROUP_TOO_LARGE":
      return "group_too_large";
    case "TOUR_DATE_UNAVAILABLE":
    case "NOT_FOUND":
      return "date_closed";
    case "TOO_MANY_OPEN_REQUESTS":
      return "too_many_requests";
    default:
      return "other";
  }
}
