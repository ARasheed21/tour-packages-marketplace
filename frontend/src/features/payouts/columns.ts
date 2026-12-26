import type { Columns } from "@/components/ui/list-panel";

/* The columns of the list of payouts. Each row follows the same order. */

export const PAYOUT_COLUMNS: Columns = {
  grid: "@4xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1.8fr)_minmax(0,1.2fr)_minmax(11.5rem,1fr)_1rem]",
  heads: ["Payout", "Amount", "When", "State"],
};
