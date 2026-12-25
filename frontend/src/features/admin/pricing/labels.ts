import type { PricingReport } from "../api";

/** The rules of backend/app/pricing_config.py in words. */
export const REASON: Record<string, string> = {
  filling_fast: "Filling fast",
  filling_early: "Filling early",
  many_left: "Many places left",
  below_similar: "Below similar tours",
  above_similar: "Above similar tours",
};

type Result = PricingReport["results"][number];

export const ANSWER: Record<Result["answer"], Record<Result["direction"], string>> = {
  used: { raise: "Used, higher price", cut: "Used, lower price" },
  dismissed: { raise: "Dismissed, higher price", cut: "Dismissed, lower price" },
};

/** Bookings a day are far below one for most dates. */
export function perDay(value: number): string {
  return value > 0 && value < 0.01 ? "under 0.01" : value.toFixed(2);
}
