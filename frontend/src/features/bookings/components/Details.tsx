import type { ReactNode } from "react";

/** Names and values, such as "Travelers: 3". Rows without a value are left out. */
export function Details({ rows }: { rows: readonly (readonly [string, ReactNode])[] }) {
  return (
    <dl className="divide-y divide-border text-sm">
      {rows
        .filter(([, value]) => value != null && value !== "")
        .map(([name, value]) => (
          <div
            key={name}
            className="grid gap-x-4 gap-y-0.5 py-3 first:pt-0 last:pb-0 sm:grid-cols-[10rem_1fr]"
          >
            <dt className="text-muted-foreground">{name}</dt>
            <dd className="min-w-0 font-medium wrap-anywhere whitespace-pre-line">{value}</dd>
          </div>
        ))}
    </dl>
  );
}
