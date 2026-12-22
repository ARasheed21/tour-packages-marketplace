import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2 } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { Link, Navigate, useSearchParams } from "react-router";
import { z } from "zod";

import { ApiError } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { LoadOne } from "@/components/ui/load-one";
import { phone } from "@/features/auth/schemas";
import { applyApiError } from "@/lib/form-errors";
import {
  formatDate,
  formatMoment,
  formatPrice,
  formatTourStart,
  formatTravelers,
} from "@/lib/format";
import { leaveTo } from "@/lib/leave";
import { useDocumentTitle } from "@/lib/use-document-title";

import {
  type Booking,
  type BookingPayment,
  checkPayment,
  keepPayment,
  paymentQuery,
  startPayment,
} from "./api";
import { BookingLoader } from "./components/BookingLoader";
import { DateLeaf } from "./components/DateLeaf";
import { Refunds, TestMode } from "./components/PaymentReceipt";
import { bookingPath } from "./paths";
import { amountText, rateText } from "./payment";
import { statusText } from "./status";

/** The API allows ten questions a minute. After about a minute the payer is told to come back. */
const ASK_EVERY_MS = 7_000;
const ASK_AT_MOST = 9;

export function PaymentPage() {
  return (
    <BookingLoader>
      {(booking) =>
        booking.payment_required ? (
          <LoadedPayment booking={booking} />
        ) : (
          <Navigate to={bookingPath(booking.id)} replace />
        )
      }
    </BookingLoader>
  );
}

function LoadedPayment({ booking }: { booking: Booking }) {
  useDocumentTitle(`Pay for ${booking.tour.title}`);
  return (
    <div className="mx-auto max-w-2xl">
      <h1 className="text-[clamp(1.35rem,2.5vw,1.75rem)] leading-tight font-bold">
        Pay for your booking
      </h1>
      <Card className="mt-5 flex items-center gap-4 p-5">
        <DateLeaf date={booking.date} />
        <div className="min-w-0">
          <p className="font-semibold wrap-anywhere text-heading">{booking.tour.title}</p>
          <p className="mt-0.5 text-sm wrap-anywhere">With {booking.provider.business_name}</p>
          <p className="mt-0.5 text-sm">
            {formatTravelers(booking.number_of_travelers)},{" "}
            {formatTourStart(booking.starts_at, booking.time_zone)}
          </p>
        </div>
      </Card>
      <div className="mt-5 grid gap-5">
        <LoadOne query={useQuery(paymentQuery(booking.id))} what="payment" gone={null}>
          {(payment) => <Payment booking={booking} payment={payment} />}
        </LoadOne>
        <Button asChild variant="outline" className="justify-self-start">
          <Link to={bookingPath(booking.id)}>View booking</Link>
        </Button>
      </div>
    </div>
  );
}

function isSettled(payment: BookingPayment): boolean {
  return (
    payment.state === "paid" || payment.declined || payment.booking_status !== "awaiting_payment"
  );
}

/**
 * Asks for the result after the payer came back, until there is one. What the address says about
 * it doesn't count: anybody can write that.
 */
function useResult(payment: BookingPayment) {
  const queryClient = useQueryClient();
  const [params] = useSearchParams();
  const returned = params.has("returned") && !isSettled(payment);
  const id = payment.booking_id;
  const check = useQuery({
    queryKey: ["bookings", "payment-check", id],
    queryFn: () => checkPayment(id),
    enabled: returned,
    refetchInterval: ({ state }) =>
      (state.data && isSettled(state.data)) ||
      state.dataUpdateCount + state.errorUpdateCount >= ASK_AT_MOST
        ? false
        : ASK_EVERY_MS,
    retry: false,
    gcTime: 0,
    staleTime: Infinity,
  });
  const { data, isFetching } = check;
  useEffect(() => {
    if (data) keepPayment(queryClient, data);
  }, [data, queryClient]);
  // It ends with the last question, not with the last answer, so the text doesn't flicker.
  const [over, setOver] = useState(false);
  useEffect(() => {
    if (!returned) return undefined;
    const timer = setTimeout(() => setOver(true), ASK_EVERY_MS * ASK_AT_MOST);
    return () => clearTimeout(timer);
  }, [returned]);
  return {
    asking: returned && (!over || isFetching),
    unknown: returned && over && !isFetching,
  };
}

function Payment({ booking, payment }: { booking: Booking; payment: BookingPayment }) {
  const { asking, unknown } = useResult(payment);
  return (
    <>
      {payment.mode === "test" ? <TestMode /> : null}
      {payment.state === "paid" ? (
        <Paid payment={payment} />
      ) : payment.booking_status !== "awaiting_payment" ? (
        <Card className="p-5 sm:p-6">
          <p className="max-w-prose">{statusText(booking, new Date())}</p>
        </Card>
      ) : asking ? (
        <Card className="p-5 sm:p-6">
          <p role="status" className="max-w-prose">
            <span className="font-semibold">We are checking your payment.</span> This takes a few
            seconds. Please don&apos;t pay again.
          </p>
        </Card>
      ) : (
        <ToPay payment={payment} unknown={unknown} />
      )}
    </>
  );
}

function Paid({ payment }: { payment: BookingPayment }) {
  const { refunds = [] } = payment;
  const late = refunds.some((refund) => refund.reason === "paid_late");
  const confirmed = !late && payment.booking_status !== "cancelled";
  return (
    <Card className="p-5 sm:p-6">
      <div role="status" className="flex items-start gap-3">
        {confirmed ? (
          <CheckCircle2 className="size-7 shrink-0 text-success" strokeWidth={1.75} aria-hidden />
        ) : null}
        <div>
          <p className="text-lg font-semibold">
            {confirmed
              ? "Paid. Your booking is confirmed."
              : late
                ? "Your payment came too late."
                : "This booking was cancelled."}
          </p>
          <p className="mt-1">
            You paid {amountText(payment)}
            {payment.paid_at ? ` on ${formatMoment(payment.paid_at)}` : ""}.
          </p>
        </div>
      </div>
      {refunds.length ? (
        <div className="mt-4">
          <Refunds payment={payment} />
        </div>
      ) : null}
    </Card>
  );
}

const TEXT_LINK = "font-semibold text-primary underline underline-offset-4";

function ToPay({ payment, unknown }: { payment: BookingPayment; unknown: boolean }) {
  const amount = amountText(payment);
  const due = payment.due_at;
  if (due && new Date() >= new Date(due))
    return (
      <Alert>
        <p>
          The time to pay is over. If you have paid, your booking is confirmed soon. If not, it
          expires and your places are released.
        </p>
      </Alert>
    );
  if (!amount)
    return (
      <Alert>
        <p>
          Paying online is paused at the moment. Please come back a little later
          {due ? `. Your places are held until ${formatMoment(due)}` : ""}.
        </p>
      </Alert>
    );
  return (
    <Card className="p-5 sm:p-6">
      {payment.declined ? (
        <Problem>
          The payment didn&apos;t go through, and nothing was charged. Try again, or use another
          card or wallet.
        </Problem>
      ) : unknown ? (
        <Problem>
          We haven&apos;t heard of a payment yet. If you have paid, please wait: this page and an
          email tell you as soon as it arrives. Pay only if you know that you haven&apos;t.
        </Problem>
      ) : null}
      <p className="text-sm text-muted-foreground">To pay</p>
      <p className="text-3xl font-bold text-heading">{amount}</p>
      <p className="mt-1 text-sm">
        {formatPrice(payment.price, payment.price_currency)} at {rateText(payment)}
        {payment.rate_day ? `, the rate of ${formatDate(payment.rate_day)}` : ""}.{" "}
        <a className={TEXT_LINK} href="https://www.exchangerate-api.com" rel="noreferrer">
          Rates by Exchange Rate API
        </a>
      </p>
      {due ? (
        <p className="mt-3 max-w-prose">
          Pay by <span className="font-semibold">{formatMoment(due)}</span>, or the booking expires
          and your places are released.
        </p>
      ) : null}
      <p className="mt-3 max-w-prose text-sm text-muted-foreground">
        You pay on the page of our payment company, Paymob, and come back here afterwards. We never
        see your card number. If your card isn&apos;t in Egyptian pounds, your bank converts the
        amount and may add a fee.
      </p>
      <PayForm payment={payment} amount={amount} again={unknown} />
    </Card>
  );
}

function Problem({ children }: { children: ReactNode }) {
  return (
    <Alert tone="danger" className="mb-5">
      <p>{children}</p>
    </Alert>
  );
}

const WHY_NOT: Record<string, string> = {
  PAYMENT_STARTING: "The payment page is still being prepared. Try again in a moment.",
  PAYMENT_UNAVAILABLE:
    "The payment page can't be opened right now. Nothing was charged. Please try again in a few minutes.",
  PAYMENT_DEADLINE_PASSED: "The time to pay is over.",
};

function PayForm({
  payment,
  amount,
  again,
}: {
  payment: BookingPayment;
  amount: string;
  /** The last page was used without a result, so another one is needed. */
  again: boolean;
}) {
  const queryClient = useQueryClient();
  const [problem, setProblem] = useState<string | null>(null);
  // Stays on while the browser is leaving, so nobody presses twice.
  const [leaving, setLeaving] = useState<"pay" | "fresh" | null>(null);
  const needed = payment.phone_needed;
  const form = useForm({
    resolver: zodResolver(
      z.object({ phone: needed ? phone.refine(Boolean, "Enter a phone number.") : z.any() }),
    ),
    defaultValues: { phone: "" },
  });

  const pay = (kind: "pay" | "fresh") =>
    form.handleSubmit(async ({ phone: typed }) => {
      setProblem(null);
      setLeaving(kind);
      try {
        const options = {
          fresh: kind === "fresh" || again,
          ...(needed ? { phone: typed as string } : {}),
        };
        leaveTo(await startPayment(payment.booking_id, options));
      } catch (error) {
        setLeaving(null);
        const code = error instanceof ApiError ? error.code : "";
        setProblem(WHY_NOT[code] ?? applyApiError(error, form.setError, ["phone"]));
        // It was paid or closed meanwhile, or a phone number is needed: show how it is now.
        if (error instanceof ApiError && [404, 409, 422].includes(error.status))
          void queryClient.invalidateQueries({ queryKey: ["bookings"] });
      }
    });

  return (
    <form className="mt-5 grid gap-4" noValidate onSubmit={pay("pay")}>
      {needed ? (
        <FormField
          label="Phone"
          hint="Paymob needs it. The provider sees it once your booking is confirmed."
          error={form.formState.errors.phone?.message as string | undefined}
        >
          <Input type="tel" autoComplete="tel" className="max-w-xs" {...form.register("phone")} />
        </FormField>
      ) : null}
      {problem ? <Alert tone="danger">{problem}</Alert> : null}
      <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
        <Button type="submit" size="lg" loading={leaving === "pay"} disabled={leaving !== null}>
          Pay {amount}
        </Button>
        {payment.waiting && !again ? (
          <Button
            type="button"
            variant="link"
            loading={leaving === "fresh"}
            disabled={leaving !== null}
            onClick={pay("fresh")}
          >
            The payment page doesn&apos;t open? Get a new one
          </Button>
        ) : null}
      </div>
    </form>
  );
}
