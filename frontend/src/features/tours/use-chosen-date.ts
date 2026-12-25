import { useSearchParams } from "react-router";

import { isOver, monthOf, readMonth } from "@/lib/months";

import type { TourDate } from "./api";

export interface MonthOption {
  /** Such as "2027-03". */
  month: string;
  dates: TourDate[];
  /** Whether one of the dates has places left. */
  open: boolean;
}

export interface DateChoice {
  /** The months to choose from, soonest first. */
  months: MonthOption[];
  /** The month whose dates are shown. Null when the tour has no dates, or before they load. */
  shown: MonthOption | null;
  /** The date to book. Null when nothing in the month can be booked, or the chosen date is gone. */
  chosen: TourDate | null;
  /** Why no date is chosen while others can be booked: the date is gone, or the month is full. */
  missing: "date" | "month" | null;
  choose: (id: string) => void;
  chooseMonth: (month: string) => void;
}

const isOpen = (date: TourDate) => date.available_capacity > 0;

function byMonth(dates: TourDate[], asked: string | null): MonthOption[] {
  const months = [...new Set(dates.map(({ date }) => monthOf(date)))];
  // Somebody looked for this month. It stays, so that the page can say it has no dates.
  if (asked && months.length > 0 && !months.includes(asked)) months.push(asked);
  return months.sort().map((month) => {
    const own = dates.filter(({ date }) => monthOf(date) === month);
    return { month, dates: own, open: own.some(isOpen) };
  });
}

/**
 * One month at a time: that of the chosen date, else the one from the search, else the first with
 * places. In it the first date with places is chosen, until somebody chooses another. Both choices
 * are kept in the address, so they are still there when they come back. When the chosen date sells
 * out, no other day is chosen for them.
 */
export function useChosenDate(dates: TourDate[] = []): DateChoice {
  const [params, setParams] = useSearchParams();
  const wanted = params.get("date");
  const inAddress = readMonth(params.get("month"));
  // A month that is over here can still have dates where the tour happens.
  const asked =
    inAddress && (!isOver(inAddress) || dates.some(({ date }) => monthOf(date) === inAddress))
      ? inAddress
      : null;

  const wantedDate = dates.find((date) => date.id === wanted);
  const months = byMonth(dates, asked);
  const month = wantedDate ? monthOf(wantedDate.date) : asked;
  const shown =
    months.find((option) => option.month === month) ??
    months.find((option) => option.open) ??
    months[0] ??
    null;
  const chosen =
    (wanted ? [wantedDate].find((date) => date && isOpen(date)) : shown?.dates.find(isOpen)) ??
    null;

  const change = (edit: (params: URLSearchParams) => void) =>
    setParams(
      (current) => {
        edit(current);
        return current;
      },
      { replace: true, preventScrollReset: true },
    );
  return {
    months,
    shown,
    chosen,
    missing: chosen || !dates.some(isOpen) ? null : wanted ? "date" : "month",
    choose: (id) =>
      change((current) => {
        current.set("date", id);
        // Should the date disappear, its month still says which others to show.
        const date = dates.find((other) => other.id === id);
        if (date) current.set("month", monthOf(date.date));
      }),
    chooseMonth: (next) =>
      change((current) => {
        current.set("month", next);
        current.delete("date");
      }),
  };
}
