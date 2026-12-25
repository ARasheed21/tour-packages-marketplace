import { cn } from "@/lib/cn";

import { PenaltyTable, PolicyText } from "./CancellationTerms";
import { type CancellationTerms, periods } from "./terms";

/** More periods than this don't fit side by side on a phone. */
const MOST = 3;

/** A cancellation policy as a bar from the request to the start: turquoise is free. */
export function CancellationBar({ terms }: { terms: CancellationTerms }) {
  const parts = periods(terms);
  return (
    <div className="grid gap-4">
      <PolicyText terms={terms} />
      {parts.length > MOST ? (
        <PenaltyTable terms={terms} />
      ) : (
        <ol aria-label="What cancelling costs" className="flex max-w-prose gap-1">
          {parts.map(({ when, percent }, index) => (
            <li
              key={when}
              className={cn(
                "group min-w-0 flex-1",
                index === 0 && (parts.length < MOST ? "flex-2" : "sm:flex-2"),
              )}
            >
              <span
                aria-hidden
                className={cn(
                  "block h-3 group-first:rounded-l-full group-last:rounded-r-full",
                  percent === 0 ? "bg-accent" : percent === 100 ? "bg-primary" : "bg-accent-deep",
                )}
              />
              <span
                className={cn(
                  "mt-2 block font-semibold",
                  percent === 0 ? "text-accent-text" : "text-heading",
                )}
              >
                {percent === 0
                  ? "Free"
                  : percent === 100
                    ? "Full price"
                    : `${percent}% of the price`}
              </span>
              <span className="block text-sm text-muted-foreground">{when}</span>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
