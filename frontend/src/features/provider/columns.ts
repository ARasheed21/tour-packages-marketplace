import type { Columns } from "@/components/ui/list-panel";

/* The columns of the lists. Each row follows the same order. */

export const TOUR_COLUMNS: Columns = {
  grid: "@4xl:grid-cols-[4rem_minmax(0,2fr)_minmax(0,1fr)_5rem_minmax(0,1.3fr)_minmax(9rem,1.5fr)_1rem]",
  heads: ["", "Tour", "Place", "Length", "Price", "State"],
};

export const BOOKING_COLUMNS: Columns = {
  grid: "@4xl:grid-cols-[9rem_minmax(0,1.6fr)_minmax(0,1fr)_6.5rem_5.5rem_minmax(11.5rem,1.5fr)_1rem]",
  heads: ["Trip", "Tour", "Traveler", "People", "Total", "State"],
};

export const EARNING_COLUMNS: Columns = {
  grid: "@4xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)_minmax(0,1.2fr)_minmax(0,1.6fr)_6.5rem_minmax(9.5rem,1.3fr)_1rem]",
  heads: ["Tour", "Traveler", "Ended", "Paid", "Your share", "State"],
};
