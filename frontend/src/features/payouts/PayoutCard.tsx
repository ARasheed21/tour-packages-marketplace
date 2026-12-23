import { Badge } from "@/components/ui/badge";
import { RowCard } from "@/features/admin/components/RowCard";
import { formatAgo, formatDate, formatPrice } from "@/lib/format";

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
    <RowCard
      to={to}
      title={
        withProvider ? `${payout.provider_name}, ${payout.number ?? "draft"}` : payoutTitle(payout)
      }
      badge={<Badge look={look}>{label}</Badge>}
    >
      <p>
        <span className="font-semibold">{formatPrice(payout.total, payout.currency)}</span> for{" "}
        {countBookings(payout.bookings)}
        {payout.mode === "test" ? ", test, no real money" : ""}
      </p>
      <p className="text-muted-foreground">
        {payout.transfer_date
          ? `Sent ${formatDate(payout.transfer_date)}`
          : `Prepared ${formatAgo(payout.created_at)}`}
      </p>
      {payout.stale ? <p className="font-medium text-danger">Waiting for over a week</p> : null}
    </RowCard>
  );
}
