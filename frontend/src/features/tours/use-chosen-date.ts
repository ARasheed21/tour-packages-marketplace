import { useSearchParams } from "react-router";

import type { TourDate } from "./api";

export interface DateChoice {
  /** The date to book. Null when nothing can be booked, or when the chosen date is gone. */
  chosen: TourDate | null;
  /** The date somebody chose can't be booked any more, and others can. */
  gone: boolean;
  choose: (id: string) => void;
}

/**
 * The first date with places, until somebody chooses one. Their choice is kept in the address, so
 * it is still there when they come back. When it sells out, no other day is chosen for them.
 */
export function useChosenDate(dates: TourDate[] | undefined): DateChoice {
  const [params, setParams] = useSearchParams();
  const wanted = params.get("date");
  const open = dates?.filter((date) => date.available_capacity > 0) ?? [];
  const chosen = (wanted ? open.find((date) => date.id === wanted) : open[0]) ?? null;
  return {
    chosen,
    gone: !chosen && open.length > 0,
    choose: (id) =>
      setParams(
        (current) => {
          current.set("date", id);
          return current;
        },
        { replace: true, preventScrollReset: true },
      ),
  };
}
