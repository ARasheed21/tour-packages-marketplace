import type { Bar } from "@/components/charts/BarChart";
import { formatDate } from "@/lib/format";

import type { Overview } from "./api";

/** "Dec 20" */
export function shortDay(day: string): string {
  return new Date(day).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
}

/** One number of the report over time, such as "visits". */
export function overviewBars({ by, series }: Overview, name: string): Bar[] {
  return series.map(({ start, values }) => ({
    id: start,
    short: shortDay(start),
    long: by === "week" ? `in the week from ${shortDay(start)}` : `on ${formatDate(start)}`,
    value: values[name] ?? 0,
  }));
}
