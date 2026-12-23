import { useMutation } from "@tanstack/react-query";
import { z } from "zod";

import { errorMessage } from "@/api/errors";
import { ActionDialog } from "@/components/ui/action-dialog";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { Quote, Section } from "@/components/ui/section";
import { PayoutHeading, PrintButton, ReceiptPaper } from "@/features/payouts/Receipt";
import { PAYOUT_STATUS, payoutTitle } from "@/features/payouts/state";
import { formatMoment, formatPrice } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";

import { forgetAll, keepOne } from "../api";
import { OnePage, StatusCard, TextLink } from "../components/OnePage";
import { listPath, onePath } from "../paths";
import { ProviderBankAccount } from "../providers/OnlineEarnings";
import { useDecision } from "../use-decision";
import {
  type AdminPayout,
  askSettlement,
  cancelPayout,
  payoutQuery,
  refreshPayout,
  type Settlement,
  solvePayout,
} from "./api";
import { IssueForm } from "./IssueForm";

const LIST = { to: listPath("payouts"), label: "Payouts" };

export function PayoutPage() {
  return (
    <OnePage query={payoutQuery} what="payout" list={LIST}>
      {(payout) => <Payout payout={payout} />}
    </OnePage>
  );
}

function statusText({ status, number, mode }: AdminPayout): string {
  switch (status) {
    case "draft":
      return mode === "test"
        ? "Its bookings are reserved. This is a test, so don't send any money: fill in the form as if you had."
        : "Its bookings are reserved. Make the transfer in your bank, then make the receipt here.";
    case "issued":
      return "The provider has the receipt. They haven't said yet whether the money arrived.";
    case "problem":
      return "The provider says that something is wrong. Look at it with your bank, then answer them, or cancel the receipt if the money came back.";
    case "confirmed":
      return "The provider says that the money arrived.";
    case "cancelled":
      return number
        ? "This receipt doesn't count any more. Its bookings can be paid out again."
        : "This draft was given up. Its bookings can be paid out again.";
  }
}

const typed = (missing: string) =>
  z.string().trim().min(1, missing).max(1000, "Use at most 1000 characters.");

function Payout({ payout }: { payout: AdminPayout }) {
  useDocumentTitle(payoutTitle(payout));
  const { queryClient, status, dialog } = useDecision();
  const { id, number } = payout;
  const { label, look } = PAYOUT_STATUS[payout.status];
  const keep = async (answer: Promise<AdminPayout>) =>
    keepOne(queryClient, "payouts", await answer);
  const draft = payout.status === "draft";
  return (
    <>
      <PayoutHeading receipt={payout}>
        {`${formatPrice(payout.total, payout.currency)} to ${payout.provider_name}`}
      </PayoutHeading>
      <div className="grid gap-5">
        <div className="print:hidden">
          <StatusCard
            ref={status}
            badge={<Badge look={look}>{label}</Badge>}
            text={statusText(payout)}
            actions={
              <>
                {number ? <PrintButton /> : null}
                <ActionDialog
                  label="Answer the provider"
                  button={{ variant: "primary" }}
                  offered={payout.status === "problem"}
                  title="Answer the provider"
                  description="They read it on the receipt and in an email. The receipt stays, and they can still say that the money arrived or that something is wrong."
                  confirmLabel="Send answer"
                  field={{
                    name: "note",
                    label: "Your answer",
                    schema: typed("Write what you found."),
                    input: <Textarea rows={4} />,
                  }}
                  run={(note) => keep(solvePayout(id, note))}
                  {...dialog}
                />
                <ActionDialog
                  label="Give up this draft"
                  offered={draft}
                  danger
                  title="Give up this draft?"
                  description="Its bookings can be paid out again. Do this only if you haven't sent the money."
                  run={() => keep(cancelPayout(id, null))}
                  {...dialog}
                />
                <ActionDialog
                  label="Cancel this receipt"
                  offered={payout.status === "issued" || payout.status === "problem"}
                  danger
                  keepLabel="Keep it"
                  title="Cancel this receipt?"
                  description="Do this when the money didn't go out or came back. The receipt stays readable, marked as cancelled, and its bookings can be paid out again. The provider gets an email."
                  field={{
                    name: "reason",
                    label: "Reason",
                    hint: "The provider reads it.",
                    schema: typed("Write why it is cancelled."),
                    input: <Textarea rows={3} />,
                  }}
                  run={(reason) => keep(cancelPayout(id, reason))}
                  {...dialog}
                />
              </>
            }
          >
            {payout.problem_note ? (
              <Quote title="What the provider wrote">{payout.problem_note}</Quote>
            ) : null}
            {payout.solved_note && payout.solved_at ? (
              <Quote title={`Our answer, ${formatMoment(payout.solved_at)}`}>
                {payout.solved_note}
              </Quote>
            ) : null}
            {payout.cancel_reason ? (
              <Quote title="Why it was cancelled">{payout.cancel_reason}</Quote>
            ) : null}
          </StatusCard>
        </div>
        {draft ? <Draft payout={payout} onIssued={() => status.current?.focus()} /> : null}
        <ReceiptPaper receipt={payout} bookingPath={(booking) => onePath("bookings", booking)} />
        <p className="text-sm print:hidden">
          <TextLink to={onePath("providers", payout.provider_id)}>Open the provider</TextLink>
        </p>
      </div>
    </>
  );
}

function Draft({ payout, onIssued }: { payout: AdminPayout; onIssued: () => void }) {
  return (
    <>
      {payout.stale ? (
        <Alert tone="danger">
          This draft waits for over a week. If the money was sent, make the receipt. If not, give it
          up, so that its bookings can be paid out.
        </Alert>
      ) : null}
      {payout.change ? <Changed payout={payout} change={payout.change} /> : null}
      <Section title="1. Send the money">
        <div className="grid gap-6">
          <ProviderBankAccount providerId={payout.provider_id} />
          <SettlementCheck payout={payout} />
        </div>
      </Section>
      <Section title="2. Make the receipt">
        <IssueForm payout={payout} onIssued={onIssued} />
      </Section>
    </>
  );
}

function Changed({
  payout,
  change,
}: {
  payout: AdminPayout;
  change: NonNullable<AdminPayout["change"]>;
}) {
  const { queryClient } = useDecision();
  const refresh = useMutation({
    mutationFn: () => refreshPayout(payout.id),
    onSuccess: (fresh) => keepOne(queryClient, "payouts", fresh),
    onError: () => forgetAll(queryClient),
  });
  const { currency } = payout;
  return (
    <Alert tone="danger">
      <p className="font-semibold">Something changed since you prepared this.</p>
      {change.bookings ? (
        <p>
          The bookings in it bring {formatPrice(change.total_now, currency)} now, not{" "}
          {formatPrice(payout.total, currency)}, for example because of a refund or a reported
          problem.
        </p>
      ) : null}
      {change.account ? <p>The provider has another bank account now.</p> : null}
      <p>If you haven&apos;t sent the money yet, bring the draft up to date first.</p>
      {refresh.isError ? (
        <p className="font-semibold">{errorMessage(refresh.error)} You can give up the draft.</p>
      ) : null}
      <div className="mt-2">
        <Button
          size="sm"
          variant="outline"
          loading={refresh.isPending}
          onClick={() => refresh.mutate()}
        >
          Bring up to date
        </Button>
      </div>
    </Alert>
  );
}

function settlementText({ settled, not_settled: not, unknown }: Settlement, test: boolean): string {
  const all = settled + not + unknown;
  const known = `Paymob has sent us the money of ${settled} of ${all} payments.`;
  if (settled === all) return known;
  if (test) return `${known} That is normal in test mode, because no money moves.`;
  if (unknown === all) return "Paymob doesn't say. Look at the transfers in its dashboard.";
  const rest = unknown ? ` It says nothing about ${unknown}.` : "";
  return `${known}${rest} You can still pay the provider, but then it is from your own money for now.`;
}

/** A hint only. The bank statement is what counts. */
function SettlementCheck({ payout }: { payout: AdminPayout }) {
  const ask = useMutation({ mutationFn: () => askSettlement(payout.id) });
  return (
    <div className="grid justify-items-start gap-3 text-sm">
      <div>
        <h3 className="font-semibold">Did Paymob send us this money?</h3>
        <p className="mt-0.5 text-muted-foreground">
          Good to know before you pay it on. It changes nothing here.
        </p>
      </div>
      <Button size="sm" variant="outline" loading={ask.isPending} onClick={() => ask.mutate()}>
        Ask Paymob
      </Button>
      <div aria-live="polite" className="empty:hidden">
        {ask.data ? <p>{settlementText(ask.data, payout.mode === "test")}</p> : null}
        {ask.isError ? <p className="text-danger">{errorMessage(ask.error)}</p> : null}
      </div>
    </div>
  );
}
