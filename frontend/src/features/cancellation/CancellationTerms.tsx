import { cn } from "@/lib/cn";

import {
  type CancellationTerms as Terms,
  type Departure,
  formatPenalty,
  penaltyFor,
  periods,
} from "./terms";

interface PenaltyTableProps {
  terms: Pick<Terms, "rules">;
  departure?: Departure;
  price?: { total: string; currency: string };
}

/**
 * A cancellation policy in words and as a table. With a departure it names the real moments, and
 * with a price also what each period would cost.
 */
export function CancellationTerms({ terms, ...rest }: PenaltyTableProps & { terms: Terms }) {
  return (
    <div className="grid gap-3">
      <PolicyText terms={terms} />
      <PenaltyTable terms={terms} {...rest} />
    </div>
  );
}

export function PolicyText({ terms }: { terms: Terms }) {
  return (
    <p className="max-w-prose leading-relaxed wrap-anywhere whitespace-pre-line">
      <span className="font-semibold">{terms.name}.</span> {terms.description}
    </p>
  );
}

export function PenaltyTable({ terms, departure, price }: PenaltyTableProps) {
  return (
    <table className="w-full max-w-prose border-collapse text-left text-sm">
      <caption className="sr-only">Penalty for cancelling an accepted booking</caption>
      <thead>
        <tr className="border-b border-border text-muted-foreground">
          <th scope="col" className="py-2 pr-4 font-normal">
            When you cancel
          </th>
          <th scope="col" className="py-2 font-normal">
            Penalty
          </th>
        </tr>
      </thead>
      <tbody className="divide-y divide-border">
        {periods(terms, departure, new Date()).map(({ when, percent, over }) => (
          <tr key={when} className={cn(over && "text-muted-foreground")}>
            <th scope="row" className="py-2 pr-4 font-normal">
              {when}
              {over ? " (over)" : null}
            </th>
            <td className="py-2 align-top font-semibold whitespace-nowrap">
              {percent === 0
                ? "Free"
                : price
                  ? formatPenalty(
                      {
                        penalty_percent: percent,
                        penalty_amount: penaltyFor(price.total, percent),
                      },
                      price.currency,
                    )
                  : `${percent}%`}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
