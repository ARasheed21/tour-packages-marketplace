import { useRef } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Quote, Section } from "@/components/ui/section";
import { tourPath } from "@/features/tours/paths";
import { TourStart } from "@/components/time/tour-start";
import { formatMoment, formatPrice, formatTravelers } from "@/lib/format";
import { mailto } from "@/lib/mail";
import { useDocumentTitle } from "@/lib/use-document-title";

import type { Booking } from "./api";
import { BookingCancellation } from "./components/BookingCancellation";
import { BackToBookings, BookingLoader } from "./components/BookingLoader";
import { CancelBooking } from "./components/CancelBooking";
import { ReportProblem } from "./components/ReportProblem";
import { DateLeaf } from "./components/DateLeaf";
import { Details } from "./components/Details";
import { ReviewBooking } from "./components/ReviewBooking";
import { PaymentReceipt } from "./components/PaymentReceipt";
import { StatusBadge } from "./components/StatusBadge";
import { paymentPath } from "./paths";
import { canCancel, cancelRule, canReportProblem, statusLabel, statusText } from "./status";

/** Nobody can have paid yet, or the payment page tells about it. */
const UNPAID: readonly Booking["status"][] = ["pending", "awaiting_payment", "rejected"];
const TEXT_LINK = "text-primary underline underline-offset-4";

export function BookingPage() {
  return <BookingLoader>{(booking) => <BookingDetails booking={booking} />}</BookingLoader>;
}

function BookingDetails({ booking }: { booking: Booking }) {
  useDocumentTitle(booking.tour.title);
  const now = new Date();
  const status = useRef<HTMLDivElement>(null);
  const over = booking.status === "cancelled" || booking.status === "rejected";
  const rule = cancelRule(booking, now);

  return (
    <>
      <BackToBookings />
      <div className="mt-3 flex items-start gap-4 sm:gap-5">
        <DateLeaf date={booking.date} faded={over} />
        <div className="min-w-0">
          <h1 className="text-[clamp(1.35rem,2.5vw,1.75rem)] leading-tight font-bold wrap-anywhere">
            {booking.tour.title}
          </h1>
          <p className="mt-1 wrap-anywhere text-muted-foreground">
            With {booking.provider.business_name}
          </p>
          <p className="mt-1 wrap-anywhere">
            <TourStart startsAt={booking.starts_at} timeZone={booking.time_zone} />
          </p>
        </div>
      </div>

      <div className="mt-6 grid gap-5">
        <Card className="p-5 sm:p-6">
          {/* Takes the keyboard focus after cancelling or reviewing, when the button is gone. */}
          <div ref={status} tabIndex={-1} className="focus:outline-none">
            <StatusBadge status={booking.status} label={statusLabel(booking)} />
            <p className="mt-3 max-w-prose wrap-anywhere">{statusText(booking, now)}</p>
          </div>
          {booking.completion_hold_note ? (
            <Quote title="Your report to our team">{booking.completion_hold_note}</Quote>
          ) : null}
          {booking.provider_note ? (
            <Quote
              title={
                booking.status === "rejected"
                  ? "Reason"
                  : `Message from ${booking.provider.business_name}`
              }
            >
              {booking.provider_note}
            </Quote>
          ) : null}
          {booking.cancellation_reason ? (
            <Quote title="Reason for cancelling">{booking.cancellation_reason}</Quote>
          ) : null}
          <div className="mt-5 flex flex-wrap gap-3 empty:hidden">
            {over ? (
              <Button asChild>
                <Link to={tourPath(booking.tour)}>See other dates</Link>
              </Button>
            ) : null}
            {booking.status === "awaiting_payment" ? (
              <Button asChild>
                <Link to={paymentPath(booking.id)}>
                  {booking.payment_due_at && now >= new Date(booking.payment_due_at)
                    ? "See the payment"
                    : "Pay now"}
                </Link>
              </Button>
            ) : null}
            <CancelBooking
              booking={booking}
              offered={canCancel(booking, now)}
              onClosed={() => status.current?.focus()}
            />
            <ReportProblem
              booking={booking}
              offered={canReportProblem(booking, now)}
              onClosed={() => status.current?.focus()}
            />
          </div>
          {rule ? <p className="mt-3 text-sm text-muted-foreground">{rule}</p> : null}
        </Card>

        {booking.status === "completed" ? (
          <Section title="Your review">
            <ReviewBooking booking={booking} onSent={() => status.current?.focus()} />
          </Section>
        ) : null}

        {booking.payment_required && !UNPAID.includes(booking.status) ? (
          <PaymentReceipt booking={booking} />
        ) : null}

        <BookingCancellation booking={booking} />

        <ProviderContact provider={booking.provider} />

        <Section title="Details">
          <Details
            rows={[
              [
                "Tour",
                <Link key="tour" to={tourPath(booking.tour)} className={TEXT_LINK}>
                  {booking.tour.title}
                </Link>,
              ],
              ["Travelers", formatTravelers(booking.number_of_travelers)],
              ["Price per person", formatPrice(booking.unit_price, booking.currency)],
              ["Total", formatPrice(booking.total_price, booking.currency)],
              ["Contact name", booking.contact_name],
              ["Contact email", booking.contact_email],
              ["Contact phone", booking.contact_phone],
              ["Your note", booking.traveler_note],
              ["Requested", formatMoment(booking.created_at)],
              ["Cancelled", booking.cancelled_at ? formatMoment(booking.cancelled_at) : null],
            ]}
          />
        </Section>
      </div>
    </>
  );
}

/** The API gives these only once the booking is accepted, and only when the platform allows it. */
function ProviderContact({ provider }: { provider: Booking["provider"] }) {
  if (!provider.contact_email && !provider.phone) return null;
  return (
    <Section title={`Contact ${provider.business_name}`}>
      <Details
        rows={[
          [
            "Email",
            provider.contact_email ? (
              <a key="email" className={TEXT_LINK} href={mailto(provider.contact_email)}>
                {provider.contact_email}
              </a>
            ) : null,
          ],
          [
            "Phone",
            provider.phone ? (
              <a
                key="phone"
                className={TEXT_LINK}
                href={`tel:${provider.phone.replace(/[^\d+]/g, "")}`}
              >
                {provider.phone}
              </a>
            ) : null,
          ],
        ]}
      />
    </Section>
  );
}
