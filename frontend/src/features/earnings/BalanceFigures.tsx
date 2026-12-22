import { Alert } from "@/components/ui/alert";
import { FigureTile } from "@/features/insights/parts";
import { formatMoment, formatPrice } from "@/lib/format";

import type { Balance } from "./state";

/** Where the money of a provider stands, for the provider and for our team. */
export function BalanceFigures({ balance }: { balance: Balance }) {
  const money = (amount: string) => formatPrice(amount, balance.currency);
  return (
    <div className="grid gap-5">
      {balance.mode === "test" ? (
        <Alert>
          <p>
            <span className="font-semibold">Test mode.</span> This is no real money, and nothing of
            it is paid out.
          </p>
        </Alert>
      ) : null}
      <dl className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
        <FigureTile name="Ready for payout">{money(balance.ready)}</FigureTile>
        <FigureTile
          name="Waiting"
          note={
            balance.next_ready_at
              ? `The next is ready ${formatMoment(balance.next_ready_at)}`
              : undefined
          }
        >
          {money(balance.waiting)}
        </FigureTile>
        <FigureTile name="Upcoming" note="Paid bookings that aren't over yet">
          {money(balance.upcoming)}
        </FigureTile>
        <FigureTile name="Paid out">{money(balance.paid_out)}</FigureTile>
        {Number(balance.on_hold) > 0 ? (
          <FigureTile name="On hold" note="Our team has to look at something first">
            {money(balance.on_hold)}
          </FigureTile>
        ) : null}
      </dl>
    </div>
  );
}
