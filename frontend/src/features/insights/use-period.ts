import { useFilters } from "@/features/admin/use-filters";

import { DEFAULT_PERIOD, PERIODS } from "./api";

/** The period in the address, for everything on the page. */
export function usePeriod(): number {
  return Number(useFilters().oneOf("days", PERIODS) ?? DEFAULT_PERIOD);
}
