import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { FilterLinks } from "@/components/ui/filter-links";
import { LoadError, Skeleton } from "@/components/ui/states";
import { useFilters } from "@/features/admin/use-filters";
import { cn } from "@/lib/cn";

import { DEFAULT_PERIOD, PERIODS } from "./api";
import { usePeriod } from "./use-period";

export function PeriodLinks() {
  const { pathWith } = useFilters();
  const period = usePeriod();
  return (
    <FilterLinks
      label="Period"
      links={PERIODS.map((days) => ({
        to: pathWith({ days: days === DEFAULT_PERIOD ? null : days }),
        text: `${days} days`,
        current: Number(days) === period,
      }))}
    />
  );
}

/** A report, and what stands there while it loads or when it fails. */
export function Report<T>({
  query,
  children,
}: {
  query: UseQueryResult<T>;
  children: (data: T) => ReactNode;
}) {
  if (query.data !== undefined)
    return (
      <div
        aria-busy={query.isPlaceholderData}
        className={cn("transition-opacity", query.isPlaceholderData && "opacity-60")}
      >
        {children(query.data)}
      </div>
    );
  if (query.isError)
    return (
      <LoadError
        title="The report didn't load"
        error={query.error}
        retrying={query.isFetching}
        onRetry={() => void query.refetch()}
      />
    );
  return (
    <div role="status" className="grid gap-4">
      <span className="sr-only">Loading the report</span>
      <Skeleton className="h-28 rounded-card" />
      <Skeleton className="h-64 rounded-card" />
    </div>
  );
}

export function FigureTile({
  name,
  note,
  children,
}: {
  name: string;
  note?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div>
      <dt className="text-sm text-muted-foreground">{name}</dt>
      <dd className="mt-0.5 text-2xl font-bold text-primary">{children}</dd>
      {note ? <dd className="mt-0.5 text-xs text-muted-foreground">{note}</dd> : null}
    </div>
  );
}

export function Note({ children }: { children: ReactNode }) {
  return <p className="mt-3 text-sm text-muted-foreground">{children}</p>;
}

export interface NumberRow {
  id?: string;
  name: ReactNode;
  values: ReactNode[];
}

/** The first column says what it is, the others are numbers. */
export function NumberTable({ head, rows }: { head: string[]; rows: NumberRow[] }) {
  return (
    <table className="w-full text-sm">
      <thead>
        <tr className="border-b border-border text-muted-foreground">
          {head.map((name, i) => (
            <th
              key={name}
              scope="col"
              className={i ? "py-2 pl-3 text-right font-medium" : "py-2 text-left font-medium"}
            >
              {name}
            </th>
          ))}
        </tr>
      </thead>
      <tbody className="divide-y divide-border">
        {rows.map(({ id, name, values }, row) => (
          <tr key={id ?? row}>
            <th scope="row" className="py-2 text-left font-normal">
              {name}
            </th>
            {values.map((value, i) => (
              <td key={i} className="py-2 pl-3 text-right tabular-nums">
                {value}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** A long or wide table that scrolls in its own box, also with the keyboard. */
export function ScrollBox({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div
      className="max-h-96 overflow-auto focus-visible:outline-2 focus-visible:outline-offset-2"
      tabIndex={0}
      role="group"
      aria-label={label}
    >
      {children}
    </div>
  );
}
