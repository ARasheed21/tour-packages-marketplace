import { useInfiniteQuery } from "@tanstack/react-query";
import { Receipt } from "lucide-react";

import { InfiniteList } from "@/components/ui/infinite-list";
import { ListPanel } from "@/components/ui/list-panel";
import { EmptyState } from "@/components/ui/states";
import { PAYOUT_COLUMNS } from "@/features/payouts/columns";
import { PayoutCard } from "@/features/payouts/PayoutCard";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { ownPayoutPath } from "../paths";
import { ownPayoutsQuery } from "./api";

export function ProviderPayoutsPage() {
  useDocumentTitle("Payouts");
  return (
    <DashboardShell
      title="Payouts"
      description="Every transfer to your bank account, with a receipt that lists its bookings."
    >
      <ListPanel>
        <InfiniteList
          columns={PAYOUT_COLUMNS}
          query={useInfiniteQuery(ownPayoutsQuery)}
          what="payouts"
          empty={
            <EmptyState icon={<Receipt aria-hidden />} title="No payouts yet">
              When we send you money, the receipt shows up here and you get an email.
            </EmptyState>
          }
        >
          {(payout) => <PayoutCard payout={payout} to={ownPayoutPath(payout.id)} />}
        </InfiniteList>
      </ListPanel>
    </DashboardShell>
  );
}
