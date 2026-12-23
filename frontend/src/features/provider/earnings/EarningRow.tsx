import { Link } from "react-router";

import { Badge } from "@/components/ui/badge";
import { type Earning, EARNING_STATE } from "@/features/earnings/state";
import { formatMoment, formatPrice } from "@/lib/format";

import { providerBookingPath } from "../paths";

const OUTCOME: Partial<Record<Earning["outcome"], string>> = {
  completed: "Completed",
  no_show: "No-show",
  cancelled: "Cancelled",
};

function whenReady({ state, ready_at }: Earning): string | null {
  if (state === "waiting") return `Ready ${formatMoment(ready_at)}`;
  if (state === "on_hold") return "Our team is looking at it";
  return null;
}

/** What one booking brought, and when it can be paid out. */
export function EarningRow({ earning }: { earning: Earning }) {
  const { label, look } = EARNING_STATE[earning.state];
  const money = (amount: string) => formatPrice(amount, earning.currency);
  const back = Number(earning.kept) < Number(earning.paid);
  const next = whenReady(earning);
  const left = Number(earning.left);
  const partly = left !== 0 && left !== Number(earning.share);
  return (
    <article className="relative flex flex-col gap-3 rounded-card border border-border bg-surface p-4 shadow-card transition-shadow hover:shadow-raised sm:flex-row sm:items-center sm:justify-between sm:p-5">
      <div className="min-w-0">
        <h3 className="line-clamp-2 text-[1.0625rem] leading-snug font-semibold wrap-anywhere">
          <Link
            to={providerBookingPath(earning.booking_id)}
            className="after:absolute after:inset-0 after:rounded-card focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:outline-offset-2 focus-visible:after:outline-ring"
          >
            {earning.tour_title}
          </Link>
        </h3>
        <p className="mt-0.5 truncate text-sm text-muted-foreground">{earning.contact_name}</p>
        <p className="mt-0.5 text-sm text-muted-foreground">
          {OUTCOME[earning.outcome] ?? "Ended"} {formatMoment(earning.closed_at)}
        </p>
        <p className="mt-1 text-sm">
          Paid {money(earning.paid)}
          {back ? `, kept ${money(earning.kept)}` : ""}, commission {money(earning.commission)}
        </p>
        {partly ? (
          <p className="mt-1 text-sm">
            {left < 0
              ? `You were paid ${money(String(-left))} more before the refund. It comes off your next payout.`
              : `${money(earning.left)} of your share is still to be paid out.`}
          </p>
        ) : null}
      </div>
      <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 sm:flex-col sm:items-end">
        <p className="text-lg font-bold text-accent-text">
          <span className="sr-only">Your share: </span>
          {money(earning.share)}
        </p>
        <Badge look={look}>{label}</Badge>
        {next ? <span className="text-sm text-muted-foreground">{next}</span> : null}
      </div>
    </article>
  );
}
