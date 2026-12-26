import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { CircleCheck, Wallet } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { FilterTabs } from "@/components/ui/filter-tabs";
import { Cell, ListPanel, ListRow } from "@/components/ui/list-panel";
import { LoadOne } from "@/components/ui/load-one";
import { EmptyState } from "@/components/ui/states";
import { PAYOUT_COLUMNS } from "@/features/payouts/columns";
import { PayoutCard } from "@/features/payouts/PayoutCard";
import { countBookings } from "@/features/payouts/state";
import { formatPrice } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { AdminList } from "../components/AdminList";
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

/** The ones with a tab of their own. The others are under "More states". */
const MAIN: readonly PayoutShow[] = ["attention", "draft", "issued", "all"];

export function PayoutsPage() {
  useDocumentTitle("Payouts");
  const { pathWith, oneOf } = useFilters();
  const show = oneOf("show", SHOWS);
  const link = (one: PayoutShow | null) => ({
    to: pathWith({ show: one }),
    text: one ? SHOW[one] : "Ready to pay",
    current: one === show,
  });
  return (
    <DashboardShell
      title="Payouts"
      description="Pay providers their share of the bookings that were paid online. You make the transfer in your bank, and the receipt here."
    >
      <ListPanel>
        <FilterTabs
          label="Filter payouts"
          links={[null, ...MAIN].map(link)}
          more={SHOWS.filter((one) => !MAIN.includes(one)).map(link)}
        />
        {show ? <Payouts show={show} /> : <ReadyToPay />}
      </ListPanel>
    </DashboardShell>
  );
}

function ReadyToPay() {
  const query = useQuery(readyPayeesQuery);
  if (!query.data) {
    return (
      <div className="p-4 sm:p-5">
        <LoadOne query={query} what="list" gone={null}>
          {() => null}
        </LoadOne>
      </div>
    );
  }
  const { items, currency } = query.data;
  return items.length ? (
    <ul className="@container divide-y divide-border">
      {items.map((payee) => (
        <li key={payee.provider_id} className="min-w-0 overflow-hidden last:rounded-b-card">
          <PayeeRow payee={payee} currency={currency} />
        </li>
      ))}
    </ul>
  ) : (
    <EmptyState icon={<Wallet aria-hidden />} title="Nobody has to be paid now">
      A booking is ready once it is over and the waiting time in the settings has passed.
    </EmptyState>
  );
}

function PayeeRow({ payee, currency }: { payee: ReadyPayee; currency: string }) {
  const enough = Number(payee.total) > 0;
  return (
    <ListRow
      to={preparePayoutPath(payee.provider_id)}
      title={payee.name}
      end={
        enough ? <Badge look={{ Icon: CircleCheck, tone: "success" }}>Ready to pay</Badge> : null
      }
    >
      <Cell>
        <span className="font-semibold">{formatPrice(payee.total, currency)}</span> for{" "}
        {countBookings(payee.bookings)}
      </Cell>
      {enough ? null : (
        <Cell tone="muted">Refunds took more than what is ready. Nothing to send yet.</Cell>
      )}
    </ListRow>
  );
}

function Payouts({ show }: { show: PayoutShow }) {
  return (
    <AdminList
      columns={PAYOUT_COLUMNS}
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
