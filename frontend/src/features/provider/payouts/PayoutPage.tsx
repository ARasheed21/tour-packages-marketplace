import { useQuery, useQueryClient } from "@tanstack/react-query";
import { SearchX } from "lucide-react";
import { useRef } from "react";
import { Link, useParams } from "react-router";
import { z } from "zod";

import { ActionDialog } from "@/components/ui/action-dialog";
import { BackLink } from "@/components/ui/back-link";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { LoadOne } from "@/components/ui/load-one";
import { Quote } from "@/components/ui/section";
import { EmptyState } from "@/components/ui/states";
import { StatusCard } from "@/features/admin/components/OnePage";
import { PayoutHeading, PrintButton, ReceiptPaper } from "@/features/payouts/Receipt";
import { PAYOUT_STATUS, payoutTitle, type Receipt } from "@/features/payouts/state";
import { formatMoment, formatPrice } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";
import { isUuid } from "@/lib/uuid";

import { ownPayoutsPath, providerBookingPath } from "../paths";
import { confirmPayout, forgetPayouts, keepPayout, ownPayoutQuery, reportPayout } from "./api";

export function ProviderPayoutPage() {
  const { id = "" } = useParams();
  return (
    <div className="mx-auto max-w-5xl px-4 py-6 sm:px-6 sm:py-8 print:p-0">
      {isUuid(id) ? <Loaded key={id} id={id} /> : <Gone />}
    </div>
  );
}

function Loaded({ id }: { id: string }) {
  return (
    <LoadOne query={useQuery(ownPayoutQuery(id))} what="payout" gone={<Gone />}>
      {(receipt) => (
        <>
          <BackLink to={ownPayoutsPath()}>Payouts</BackLink>
          <Payout receipt={receipt} />
        </>
      )}
    </LoadOne>
  );
}

function Gone() {
  useDocumentTitle("Not found");
  return (
    <EmptyState
      icon={<SearchX aria-hidden />}
      title="We couldn't find this payout"
      action={
        <Button asChild>
          <Link to={ownPayoutsPath()}>See all payouts</Link>
        </Button>
      }
    >
      The address may be mistyped.
    </EmptyState>
  );
}

function statusText({ status, mode }: Receipt): string {
  switch (status) {
    case "issued":
      return mode === "test"
        ? "This is a test, so no money was sent. Answer as if you had looked at your bank account."
        : "We sent you this money. A transfer can take a few working days. Once it is in your account, please tell us.";
    case "problem":
      return "You told us that something is wrong. Our team is looking at it and will answer you here.";
    case "confirmed":
      return "You told us that the money arrived. Thank you.";
    default:
      return "This receipt doesn't count any more. Its bookings are ready to be paid out again, with a new receipt.";
  }
}

const note = z
  .string()
  .trim()
  .min(1, "Write what is wrong.")
  .max(1000, "Use at most 1000 characters.");

function Payout({ receipt }: { receipt: Receipt }) {
  useDocumentTitle(payoutTitle(receipt));
  const queryClient = useQueryClient();
  const status = useRef<HTMLDivElement>(null);
  const { label, look } = PAYOUT_STATUS[receipt.status];
  const amount = formatPrice(receipt.total, receipt.currency);
  const dialog = {
    onRefused: () => forgetPayouts(queryClient),
    onClosed: () => status.current?.focus(),
  };
  const open = receipt.status === "issued" || receipt.status === "problem";
  return (
    <>
      <PayoutHeading receipt={receipt}>{amount}</PayoutHeading>
      <div className="grid gap-5">
        <div className="print:hidden">
          <StatusCard
            ref={status}
            badge={<Badge look={look}>{label}</Badge>}
            text={statusText(receipt)}
            actions={
              <>
                <ActionDialog
                  label="The money arrived"
                  button={{ variant: "primary" }}
                  offered={open}
                  title="Did the money arrive?"
                  description={`Confirm only when ${amount} is in your bank account. This can't be taken back.`}
                  confirmLabel="Yes, it arrived"
                  run={async () => keepPayout(queryClient, await confirmPayout(receipt.id))}
                  {...dialog}
                />
                <ActionDialog
                  label="Report a problem"
                  offered={receipt.status === "issued"}
                  title="Report a problem"
                  description="For example: nothing arrived, the amount is different, or a booking is missing."
                  confirmLabel="Send report"
                  field={{
                    name: "note",
                    label: "What is wrong?",
                    hint: "Don't write your whole account number.",
                    schema: note,
                    input: <Textarea rows={4} />,
                  }}
                  run={async (text) =>
                    keepPayout(queryClient, await reportPayout(receipt.id, text))
                  }
                  {...dialog}
                />
                <PrintButton />
              </>
            }
          >
            {receipt.problem_note ? (
              <Quote title="What you wrote">{receipt.problem_note}</Quote>
            ) : null}
            {receipt.solved_note && receipt.solved_at ? (
              <Quote title={`Our answer, ${formatMoment(receipt.solved_at)}`}>
                {receipt.solved_note}
              </Quote>
            ) : null}
            {receipt.cancel_reason ? (
              <Quote title="Why it was cancelled">{receipt.cancel_reason}</Quote>
            ) : null}
          </StatusCard>
        </div>
        <ReceiptPaper receipt={receipt} bookingPath={providerBookingPath} />
      </div>
    </>
  );
}
