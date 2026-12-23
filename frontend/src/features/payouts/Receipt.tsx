import { FileText, Printer } from "lucide-react";
import { type ReactNode, useId } from "react";
import { Link } from "react-router";

import { Logo } from "@/components/brand/Logo";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Details } from "@/features/bookings/components/Details";
import { formatDate, formatMoment, formatPrice } from "@/lib/format";

import { bookingRef, outcomeText, payoutTitle, type Receipt, type ReceiptLine } from "./state";

interface ReceiptProps {
  receipt: Receipt;
  /** Where the booking is, for the one who looks. */
  bookingPath: (id: string) => string;
}

/**
 * The receipt of one transfer, the same for both sides. It shows only what was saved with it.
 * Printing the page prints this alone, so "Save as PDF" makes a file of it.
 */
export function ReceiptPaper({ receipt, bookingPath }: ReceiptProps) {
  const id = useId();
  const { currency, status } = receipt;
  const isReceipt = receipt.number !== null;
  return (
    <section aria-labelledby={id}>
      <Card className="p-5 sm:p-8 print:rounded-none print:border-0 print:p-0 print:shadow-none">
        <div className="hidden print:mb-6 print:block">
          <Logo />
        </div>
        <h2 id={id} className="text-xl font-bold wrap-anywhere">
          {isReceipt ? `Payout receipt ${receipt.number}` : "What is in this draft"}
        </h2>
        {receipt.mode === "test" ? <Mark>Test. No real money was sent.</Mark> : null}
        {isReceipt && receipt.cancelled_at ? (
          <Mark danger>
            Cancelled {formatMoment(receipt.cancelled_at)}. This receipt doesn&apos;t count any
            more.
          </Mark>
        ) : null}
        <div className="mt-6">
          <Details
            rows={[
              ["From", receipt.payer_name],
              ["To", receipt.provider_name],
              [
                "Bank account",
                receipt.account_last4 ? `Ending in ${receipt.account_last4}` : "None given",
              ],
              ["Day of the transfer", receipt.transfer_date && formatDate(receipt.transfer_date)],
              ["Bank reference", receipt.bank_reference],
              ["Receipt made", receipt.issued_at && formatMoment(receipt.issued_at)],
              [
                "Arrived",
                status === "confirmed" && receipt.answered_at
                  ? `Confirmed by ${receipt.provider_name} ${formatMoment(receipt.answered_at)}`
                  : null,
              ],
              ["Bank's confirmation", receipt.proof ? <Proof urls={receipt.proof.urls} /> : null],
            ]}
          />
        </div>
        <Lines receipt={receipt} bookingPath={bookingPath} />
        <p className="mt-6 flex flex-wrap items-baseline justify-between gap-x-4 border-t-2 border-border-strong pt-4">
          <span className="font-semibold">{isReceipt ? "Total sent" : "Total to send"}</span>{" "}
          <strong className="text-xl">{formatPrice(receipt.total, currency)}</strong>
        </p>
      </Card>
    </section>
  );
}

function Mark({ danger = false, children }: { danger?: boolean; children: ReactNode }) {
  return (
    <p
      className={`mt-3 rounded-button border px-4 py-2.5 text-sm font-semibold ${
        danger ? "border-danger/40 bg-danger-soft" : "border-primary/30 bg-primary-soft"
      }`}
    >
      {children}
    </p>
  );
}

function Proof({ urls }: { urls: Record<string, string> }) {
  // A photo has one size, a PDF is the file itself.
  const url = Object.values(urls).at(-1);
  if (!url) return "Not ready yet";
  return (
    <>
      <span className="hidden print:inline">Kept with this receipt on the website</span>
      <a
        href={url}
        target="_blank"
        rel="noreferrer"
        className="inline-flex items-center gap-1.5 rounded-control text-primary underline underline-offset-4 print:hidden"
      >
        <FileText className="size-4" aria-hidden />
        Open the file
        <span className="sr-only"> (opens in a new tab)</span>
      </a>
    </>
  );
}

const NUMBER = "py-3 pl-4 text-right align-top whitespace-nowrap";
/** On a phone these are in the first column. */
const WIDE = `${NUMBER} hidden sm:table-cell`;

function Lines({ receipt: { lines, currency }, bookingPath }: ReceiptProps) {
  const money = (amount: string) => formatPrice(amount, currency);
  return (
    <>
      <table className="mt-8 w-full text-sm">
        <caption className="sr-only">Bookings in this payout</caption>
        <thead>
          <tr className="border-b border-border-strong text-muted-foreground">
            <th scope="col" className="py-2 text-left font-medium">
              Booking
            </th>
            <th scope="col" className={`${WIDE} font-medium`}>
              Paid, after refunds
            </th>
            <th scope="col" className={`${WIDE} font-medium`}>
              Commission
            </th>
            <th scope="col" className={`${NUMBER} font-medium`}>
              Share
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {lines.map((line) => (
            <tr key={line.booking_id} className="break-inside-avoid">
              <td className="py-3">
                <LineName line={line} to={bookingPath(line.booking_id)} />
                <p className="mt-0.5 text-muted-foreground sm:hidden">
                  Paid {money(line.kept)}, commission {money(line.commission)}
                </p>
              </td>
              <td className={WIDE}>{money(line.kept)}</td>
              <td className={WIDE}>{money(line.commission)}</td>
              <td className={`${NUMBER} font-semibold`}>{money(line.share)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {lines.some((line) => line.correction) ? (
        <p className="mt-4 text-sm text-muted-foreground">
          A correction is for a booking that was in an earlier payout. It has the difference only,
          for example after a refund.
        </p>
      ) : null}
    </>
  );
}

export function LineName({ line, to }: { line: ReceiptLine; to: string }) {
  return (
    <>
      <Link
        to={to}
        className="rounded-control font-medium wrap-anywhere text-primary underline-offset-4 hover:underline print:text-foreground"
      >
        {line.tour_title}
      </Link>
      <p className="mt-0.5 text-muted-foreground">
        {line.tour_date ? `${formatDate(line.tour_date)}, ` : ""}
        {outcomeText(line.outcome).toLowerCase()}, no. {bookingRef(line.booking_id)}
      </p>
      {line.correction ? <p className="mt-0.5 font-medium">Correction</p> : null}
    </>
  );
}

export function PrintButton() {
  return (
    <Button variant="outline" onClick={() => window.print()}>
      <Printer aria-hidden />
      Print or save as PDF
    </Button>
  );
}

/** The page about one payout, without what the paper doesn't need when it is printed. */
export function PayoutHeading({ receipt, children }: { receipt: Receipt; children: string }) {
  return (
    <div className="mt-2 mb-6 min-w-0 print:hidden">
      <h1 className="text-[clamp(1.35rem,2.5vw,1.75rem)] leading-tight font-bold wrap-anywhere">
        {payoutTitle(receipt)}
      </h1>
      <p className="mt-1 wrap-anywhere text-muted-foreground">{children}</p>
    </div>
  );
}
