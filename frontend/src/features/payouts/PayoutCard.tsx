import { Badge } from "@/components/ui/badge";
import { Cell, ListRow } from "@/components/ui/list-panel";
import { formatAgo, formatDate, formatPrice } from "@/lib/format";

import { PAYOUT_COLUMNS } from "./columns";
import { countBookings, PAYOUT_STATUS, type PayoutRow, payoutTitle } from "./state";

/** One payout in a list. The admins' list also says whose it is. */
export function PayoutCard({
  payout,
  to,
  withProvider = false,
}: {
  payout: PayoutRow;
  to: string;
  withProvider?: boolean;
}) {
  const { label, look } = PAYOUT_STATUS[payout.status];
  return (
    <ListRow
      columns={PAYOUT_COLUMNS}
      to={to}
      title={
        withProvider ? `${payout.provider_name}, ${payout.number ?? "draft"}` : payoutTitle(payout)
      }
      end={<Badge look={look}>{label}</Badge>}
    >
      <Cell>
        <span className="font-semibold">{formatPrice(payout.total, payout.currency)}</span> for{" "}
        {countBookings(payout.bookings)}
        {payout.mode === "test" ? ", test, no real money" : ""}
      </Cell>
      <Cell tone="muted">
        {payout.transfer_date
          ? `Sent ${formatDate(payout.transfer_date)}`
          : `Prepared ${formatAgo(payout.created_at)}`}
      </Cell>
      {payout.stale ? (
        <Cell wide className="font-medium text-danger">
          Waiting for over a week
        </Cell>
      ) : null}
    </ListRow>
  );
}
