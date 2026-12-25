import { useState } from "react";

import type { TourDate } from "./api";

/**
 * The date somebody wants to book: the one they chose while it has places, or else the first that
 * has. Null when nothing can be booked.
 */
export function useChosenDate(dates: TourDate[] | undefined) {
  const [id, choose] = useState<string | null>(null);
  const open = dates?.filter((date) => date.available_capacity > 0) ?? [];
  return { chosen: open.find((date) => date.id === id) ?? open[0] ?? null, choose };
}
