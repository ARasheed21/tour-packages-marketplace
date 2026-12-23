import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { CircleCheck, Wallet } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { FilterLinks } from "@/components/ui/filter-links";
import { LoadOne } from "@/components/ui/load-one";
import { EmptyState } from "@/components/ui/states";
import { PayoutCard } from "@/features/payouts/PayoutCard";
import { countBookings } from "@/features/payouts/state";
import { formatPrice } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { AdminList } from "../components/AdminList";
import { RowCard } from "../components/RowCard";
import { listPath, onePath, preparePayoutPath } from "../paths";
import { useFilters } from "../use-filters";
import { type PayoutShow, payoutsQuery, type ReadyPayee, readyPayeesQuery } from "./api";

const SHOW: Record<PayoutShow, string> = {
  attention: "Needs attention",
  draft: "Drafts",
  issued: "Sent",
  problem: "Problem reported",
  confirmed: "Arrived",
  cancelled: "Cancelled",
  all: "All",
};
const SHOWS = Object.keys(SHOW) as PayoutShow[];

export function PayoutsPage() {
  useDocumentTitle("Payouts");
  const { pathWith, oneOf } = useFilters();
  const show = oneOf("show", SHOWS);
  return (
    <DashboardShell
      title="Payouts"
      description="Pay providers their share of the bookings that were paid online. You make the transfer in your bank, and the receipt here."
    >
      <FilterLinks
        label="Filter payouts"
        links={[null, ...SHOWS].map((one) => ({
          to: pathWith({ show: one }),
          text: one ? SHOW[one] : "Ready to pay",
          current: one === show,
        }))}
      />
      {show ? <Payouts show={show} /> : <ReadyToPay />}
    </DashboardShell>
  );
}

function ReadyToPay() {
  return (
    <LoadOne query={useQuery(readyPayeesQuery)} what="list" gone={null}>
      {({ items, currency }) =>
        items.length ? (
          <ul className="grid gap-4">
            {items.map((payee) => (
              <li key={payee.provider_id} className="min-w-0">
                <PayeeRow payee={payee} currency={currency} />
              </li>
            ))}
          </ul>
        ) : (
          <EmptyState icon={<Wallet aria-hidden />} title="Nobody has to be paid now">
            A booking is ready once it is over and the waiting time in the settings has passed.
          </EmptyState>
        )
      }
    </LoadOne>
  );
}

function PayeeRow({ payee, currency }: { payee: ReadyPayee; currency: string }) {
  const enough = Number(payee.total) > 0;
  return (
    <RowCard
      to={preparePayoutPath(payee.provider_id)}
      title={payee.name}
      badge={
        enough ? <Badge look={{ Icon: CircleCheck, tone: "success" }}>Ready to pay</Badge> : null
      }
    >
      <p>
        <span className="font-semibold">{formatPrice(payee.total, currency)}</span> for{" "}
        {countBookings(payee.bookings)}
      </p>
      {enough ? null : (
        <p className="text-muted-foreground">
          Refunds took more than what is ready. Nothing to send yet.
        </p>
      )}
    </RowCard>
  );
}

function Payouts({ show }: { show: PayoutShow }) {
  return (
    <AdminList
      query={useInfiniteQuery(payoutsQuery(show))}
      what={["payout", "payouts"]}
      narrowed={show !== "all"}
      all={listPath("payouts", { show: "all" })}
      none="Payouts show up here once you prepare one."
    >
      {(payout) => <PayoutCard payout={payout} to={onePath("payouts", payout.id)} withProvider />}
    </AdminList>
  );
}
