import { useMutation, useQuery } from "@tanstack/react-query";

import { errorMessage } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { LoadOne } from "@/components/ui/load-one";
import { Details } from "@/features/bookings/components/Details";
import { BalanceFigures } from "@/features/earnings/BalanceFigures";
import type { Balance } from "@/features/earnings/state";
import { formatMoment } from "@/lib/format";

import { providerBalanceQuery, revealBankAccount } from "../api";
import { TextLink } from "../components/OnePage";
import { preparePayoutPath } from "../paths";

/** What the provider has earned online, and the account that it goes to. */
export function OnlineEarnings({ providerId }: { providerId: string }) {
  return (
    <LoadOne query={useQuery(providerBalanceQuery(providerId))} what="balance" gone={null}>
      {(balance) => (
        <div className="grid gap-6">
          <BalanceFigures balance={balance} />
          {Number(balance.ready) > 0 ? (
            <p className="text-sm">
              <TextLink to={preparePayoutPath(providerId)}>Prepare a payout</TextLink>
            </p>
          ) : null}
          <BankAccount providerId={providerId} details={balance.payout_details} />
        </div>
      )}
    </LoadOne>
  );
}

/** Only the account, for the one who makes the transfer. */
export function ProviderBankAccount({ providerId }: { providerId: string }) {
  return (
    <LoadOne query={useQuery(providerBalanceQuery(providerId))} what="bank account" gone={null}>
      {(balance) => <BankAccount providerId={providerId} details={balance.payout_details} />}
    </LoadOne>
  );
}

function BankAccount({
  providerId,
  details,
}: {
  providerId: string;
  details: Balance["payout_details"];
}) {
  const reveal = useMutation({
    mutationFn: () => revealBankAccount(providerId),
    gcTime: 0, // gone from memory with the page
  });
  if (!details) {
    return (
      <p className="text-sm text-muted-foreground">
        The provider hasn&apos;t given a bank account.
      </p>
    );
  }
  return (
    <div className="grid gap-4 text-sm">
      <div>
        <h3 className="font-semibold">Bank account ending in {details.last4}</h3>
        <p className="mt-0.5 text-muted-foreground">
          Saved {formatMoment(details.changed_at)}.
          {details.paused_until
            ? ` It is new, so no payouts before ${formatMoment(details.paused_until)}.`
            : ""}
        </p>
      </div>
      <div aria-live="polite" className="empty:hidden">
        {reveal.data ? (
          <Details
            rows={[
              ["Account holder", reveal.data.account_holder],
              ["Bank", reveal.data.bank_name],
              ["IBAN", reveal.data.iban],
            ]}
          />
        ) : null}
      </div>
      {reveal.isError ? <Alert tone="danger">{errorMessage(reveal.error)}</Alert> : null}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Button
          variant="outline"
          size="sm"
          loading={reveal.isPending}
          onClick={() => (reveal.data ? reveal.reset() : reveal.mutate())}
        >
          {reveal.data ? "Hide the account" : "Show the whole account"}
        </Button>
        <p className="text-xs text-muted-foreground">Every look is in the audit log.</p>
      </div>
    </div>
  );
}
