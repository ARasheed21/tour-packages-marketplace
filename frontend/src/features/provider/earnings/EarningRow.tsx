import { Badge } from "@/components/ui/badge";
import { Cell, ListRow } from "@/components/ui/list-panel";
import { type Earning, EARNING_STATE } from "@/features/earnings/state";
import { formatMoment, formatPrice } from "@/lib/format";

import { EARNING_COLUMNS } from "../columns";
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
    <ListRow
      columns={EARNING_COLUMNS}
      heading="h3"
      to={providerBookingPath(earning.booking_id)}
      title={earning.tour_title}
      end={
        <>
          <Badge look={look}>{label}</Badge>
          {next ? <span className="text-muted-foreground">{next}</span> : null}
        </>
      }
    >
      <Cell>{earning.contact_name}</Cell>
      <Cell tone="muted">
        {OUTCOME[earning.outcome] ?? "Ended"} {formatMoment(earning.closed_at)}
      </Cell>
      <Cell>
        Paid {money(earning.paid)}
        {back ? `, kept ${money(earning.kept)}` : ""}, commission {money(earning.commission)}
      </Cell>
      <Cell className="text-base font-bold text-accent-text">
        <span className="sr-only">Your share: </span>
        {money(earning.share)}
      </Cell>
      {partly ? (
        <Cell wide>
          {left < 0
            ? `You were paid ${money(String(-left))} more before the refund. It comes off your next payout.`
            : `${money(earning.left)} of your share is still to be paid out.`}
        </Cell>
      ) : null}
    </ListRow>
  );
}
