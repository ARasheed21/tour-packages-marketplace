import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { SearchX, Wallet } from "lucide-react";

import { FilterTabs } from "@/components/ui/filter-tabs";
import { InfiniteList } from "@/components/ui/infinite-list";
import { ListPanel } from "@/components/ui/list-panel";
import { LoadOne } from "@/components/ui/load-one";
import { Section } from "@/components/ui/section";
import { EmptyState } from "@/components/ui/states";
import { useFilters } from "@/features/admin/use-filters";
import { BalanceFigures } from "@/features/earnings/BalanceFigures";
import {
  EARNING_STATE,
  EARNING_STATES,
  type EarningState,
  waitText,
} from "@/features/earnings/state";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { balanceQuery, earningsQuery } from "./api";
import { BankAccountSection } from "./BankAccountSection";
import { EARNING_COLUMNS } from "../columns";
import { EarningRow } from "./EarningRow";

export function EarningsPage() {
  useDocumentTitle("Earnings");
  const { pathWith, oneOf } = useFilters();
  const state = oneOf("state", EARNING_STATES);
  return (
    <DashboardShell
      title="Earnings"
      description="Your share of the bookings that travelers paid online, after our commission. Money you get on the day isn't here."
    >
      <LoadOne query={useQuery(balanceQuery)} what="balance" gone={null}>
        {(balance) => (
          <div className="grid gap-5">
            <Section title="Balance">
              <BalanceFigures balance={balance} />
              <p className="mt-5 max-w-prose text-sm text-muted-foreground">
                {waitText(balance.wait_days)}
              </p>
            </Section>
            <BankAccountSection balance={balance} />
          </div>
        )}
      </LoadOne>
      <h2 className="mt-8 mb-4 text-lg font-semibold">Bookings</h2>
      <ListPanel>
        <FilterTabs
          label="Filter earnings"
          links={[null, ...EARNING_STATES].map((one) => ({
            to: pathWith({ state: one }),
            text: one ? EARNING_STATE[one].label : "All",
            current: one === state,
          }))}
        />
        <EarningList state={state} />
      </ListPanel>
    </DashboardShell>
  );
}

function EarningList({ state }: { state: EarningState | null }) {
  const query = useInfiniteQuery({ ...earningsQuery(state), placeholderData: keepPreviousData });
  const empty = state ? (
    <EmptyState icon={<SearchX aria-hidden />} title="No bookings here">
      None of your earnings is in this state now.
    </EmptyState>
  ) : (
    <EmptyState icon={<Wallet aria-hidden />} title="No earnings yet">
      A booking that was paid online shows up here once it is over: when it is completed, a no-show,
      or cancelled too late to be free.
    </EmptyState>
  );
  return (
    <InfiniteList query={query} what="earnings" empty={empty} columns={EARNING_COLUMNS}>
      {(earning) => <EarningRow earning={earning} />}
    </InfiniteList>
  );
}
