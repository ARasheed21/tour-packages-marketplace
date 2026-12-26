import type { Columns } from "@/components/ui/list-panel";

/* The columns of the lists. Each row follows the same order. */

export const TOUR_COLUMNS: Columns = {
  grid: "@4xl:grid-cols-[4rem_minmax(0,1.8fr)_minmax(0,1.2fr)_minmax(0,1fr)_5rem_5.5rem_minmax(8.5rem,1.2fr)_1rem]",
  heads: ["", "Tour", "Provider", "Place", "Length", "Price", "State"],
};

export const PROVIDER_COLUMNS: Columns = {
  grid: "@4xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1.8fr)_minmax(0,1fr)_minmax(0,1.1fr)_minmax(10.5rem,1.2fr)_1rem]",
  heads: ["Business", "Person", "Place", "Joined", "State"],
};
