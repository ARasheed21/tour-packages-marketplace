import type { DismissReason } from "../api";

/** Why a provider said no to a suggested price. */
export const DISMISS_REASON: Record<DismissReason, string> = {
  too_high: "The price is too high",
  too_low: "The price is too low",
  wrong_time: "Not at this time",
  other: "Another reason",
};
