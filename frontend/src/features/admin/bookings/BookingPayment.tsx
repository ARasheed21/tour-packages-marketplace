import { useQuery } from "@tanstack/react-query";
import { useRef } from "react";

import { ApiError } from "@/api/errors";
import { ActionDialog } from "@/components/ui/action-dialog";
import { Alert } from "@/components/ui/alert";
import { Section } from "@/components/ui/section";
import { Details } from "@/features/bookings/components/Details";
import { askAgainSoon } from "@/features/bookings/payment";
import { formatMoment, formatPrice } from "@/lib/format";

import {
  type AdminPayment,
  type AdminRefund,
  bookingPaymentQuery,
  finishRefund,
  keepBookingPayment,
  retryRefund,
} from "../api";
import { useDecision } from "../use-decision";
import { RefundPayment } from "./RefundPayment";

const ATTEMPT: Record<string, string> = {
  creating: "Page being made",
  open: "Page open",
  paid: "Paid",
  failed: "Declined",
  closed: "Given up",
};

const REASON: Record<AdminRefund["reason"], string> = {
  cancelled: "The booking was cancelled",
  paid_late: "It was paid after it had closed",
  paid_twice: "It was paid twice",
  admin: "Our team",
};

/** How the last try ended, for the codes that say more than "no". */
const PROBLEM: Record<string, string> = {
  no_answer: "The payment company didn't answer, so we ask it first what happened.",
  waiting: "The payment company hasn't confirmed it yet.",
  unclear: "The payment company never said how it ended.",
  unexpected_total: "Another amount went back than we know of, so nothing was sent.",
};

const isMoving = ({ status }: AdminRefund) => status === "due" || status === "sending";

/** The payment of an online booking, with the numbers that find it in the payment dashboard. */
export function BookingPayment({ bookingId }: { bookingId: string }) {
  const { data: payment, error } = useQuery({
    ...bookingPaymentQuery(bookingId),
    retry: false,
    refetchInterval: ({ state }) =>
      askAgainSoon((state.data?.refunds ?? []).filter(isMoving).map((r) => r.created_at)),
  });
  const none = error instanceof ApiError && error.status === 404;
  return (
    <Section title="Online payment">
      {payment ? (
        <Payment bookingId={bookingId} payment={payment} />
      ) : (
        <p className="text-sm text-muted-foreground">
          {none
            ? "Nobody has tried to pay yet."
            : error
              ? "The payment didn't load. Reload the page to try again."
              : "Loading the payment…"}
        </p>
      )}
    </Section>
  );
}

function Payment({ bookingId, payment }: { bookingId: string; payment: AdminPayment }) {
  const { rate, price_currency: base, currency, refunds = [] } = payment;
  const heading = useRef<HTMLHeadingElement>(null);
  const focusRefunds = () => heading.current?.focus();
  const paid = payment.state === "paid";
  return (
    <div className="grid gap-5">
      {payment.needs_attention ? (
        <Alert tone="danger">
          <p>A refund didn&apos;t work, and needs your decision below.</p>
        </Alert>
      ) : null}
      <Details
        rows={[
          ["State", paid ? "Paid" : "Not paid yet"],
          ["Mode", payment.mode === "test" ? "Test, no real money" : "Live"],
          ["Amount", formatPrice(payment.amount, currency)],
          ["Left to refund", paid ? formatPrice(payment.left, currency) : null],
          ["Price", formatPrice(payment.price, base)],
          ["Exchange rate", `1 ${base} = ${Number(rate)} ${currency}, ${payment.rate_day}`],
          ["Commission", `${payment.commission_percent}%`],
          ["Paid on", payment.paid_at ? formatMoment(payment.paid_at) : null],
        ]}
      />
      {paid ? (
        <div>
          <h3 ref={heading} tabIndex={-1} className="text-sm font-semibold focus:outline-none">
            Refunds, newest first
          </h3>
          {refunds.length ? (
            <ul className="mt-1 divide-y divide-border text-sm">
              {refunds.map((refund) => (
                <Refund
                  key={refund.id}
                  refund={refund}
                  bookingId={bookingId}
                  currency={currency}
                  onClosed={focusRefunds}
                />
              ))}
            </ul>
          ) : (
            <p className="mt-1 text-sm text-muted-foreground">Nothing went back.</p>
          )}
          <div className="mt-3">
            <RefundPayment bookingId={bookingId} payment={payment} onClosed={focusRefunds} />
          </div>
        </div>
      ) : null}
      <div>
        <h3 className="text-sm font-semibold">Tries to pay, newest first</h3>
        <ul className="mt-1 divide-y divide-border text-sm">
          {payment.attempts.map((attempt) => (
            <li key={attempt.id} className="py-2 wrap-anywhere">
              {formatMoment(attempt.created_at)}: {ATTEMPT[attempt.status] ?? attempt.status}
              {attempt.gateway_order_id ? `. Order ${attempt.gateway_order_id}` : ""}
              {attempt.gateway_transaction_id
                ? `, transaction ${attempt.gateway_transaction_id}`
                : ""}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function refundState(refund: AdminRefund): string {
  const next = refund.next_try_at ? `, next try ${formatMoment(refund.next_try_at)}` : "";
  switch (refund.status) {
    case "done":
      return `Sent${refund.done_at ? ` ${formatMoment(refund.done_at)}` : ""}`;
    case "closed":
      return "Returned another way";
    case "needs_attention":
      return "Needs your decision";
    case "sending":
      return `Being sent${next}`;
    case "due":
      return refund.problem ? `Not sent yet${next}` : "On its way";
  }
}

function problemText(problem: string): string {
  if (problem.startsWith("refused"))
    return `The payment company refused it (${problem.replace("_", " ")}).`;
  return PROBLEM[problem] ?? problem;
}

function Refund({
  refund,
  bookingId,
  currency,
  onClosed,
}: {
  refund: AdminRefund;
  bookingId: string;
  currency: string;
  onClosed: () => void;
}) {
  const { queryClient, dialog } = useDecision();
  const amount = formatPrice(refund.amount, currency);
  const stuck = refund.status === "needs_attention";
  const keep = (payment: AdminPayment) => keepBookingPayment(queryClient, bookingId, payment);
  return (
    <li className="py-3 wrap-anywhere">
      <p>
        <span className="font-semibold">{amount}</span>. {refundState(refund)}
      </p>
      <p className="text-muted-foreground">
        {REASON[refund.reason]}, {formatMoment(refund.created_at)}. Transaction{" "}
        {refund.transaction_id}
        {refund.gateway_refund_id ? `, refund ${refund.gateway_refund_id}` : ""}
      </p>
      {refund.note ? <p className="whitespace-pre-line">Reason: {refund.note}</p> : null}
      {refund.problem ? <p>{problemText(refund.problem)}</p> : null}
      <div className="flex flex-wrap gap-3 not-empty:mt-3">
        <ActionDialog
          {...dialog}
          onClosed={onClosed}
          label="Try again"
          button={{ size: "sm" }}
          offered={stuck}
          title="Try this refund again?"
          description={`We ask the payment company what went back already, and send ${amount} only if it didn't.`}
          run={async () => keep(await retryRefund(refund.id))}
        />
        <ActionDialog
          {...dialog}
          onClosed={onClosed}
          label="I solved it myself"
          confirmLabel="Close refund"
          button={{ size: "sm" }}
          offered={stuck}
          title="Did you return the money yourself?"
          description="If it went back in the payment company's dashboard, we save the amount it tells us. If not, we save that you returned it another way, such as a bank transfer. Nothing is sent."
          run={async () => keep(await finishRefund(refund.id))}
        />
      </div>
    </li>
  );
}
