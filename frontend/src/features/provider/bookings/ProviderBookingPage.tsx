import { useQuery, useQueryClient } from "@tanstack/react-query";
import { SearchX } from "lucide-react";
import { useRef } from "react";
import { Link, useParams } from "react-router";
import { z } from "zod";

import { ActionDialog } from "@/components/ui/action-dialog";
import { BackLink } from "@/components/ui/back-link";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Textarea } from "@/components/ui/input";
import { LoadOne } from "@/components/ui/load-one";
import { Quote, Section } from "@/components/ui/section";
import { EmptyState } from "@/components/ui/states";
import { optionalText } from "@/features/auth/schemas";
import { DateLeaf } from "@/features/bookings/components/DateLeaf";
import { Details } from "@/features/bookings/components/Details";
import { BookingCancellation } from "@/features/bookings/components/BookingCancellation";
import { StatusBadge } from "@/features/bookings/components/StatusBadge";
import { CANCELLED_BY, penaltyDetail } from "@/features/cancellation/terms";
import { TourStart } from "@/components/time/tour-start";
import {
  formatDate,
  formatMoment,
  formatPrice,
  formatTourStart,
  formatTravelers,
} from "@/lib/format";
import { mailto } from "@/lib/mail";
import { isUuid } from "@/lib/uuid";
import { useDocumentTitle } from "@/lib/use-document-title";

import {
  acceptBooking,
  cancelProviderBooking,
  completeBooking,
  markNoShow,
  keepProviderBooking,
  type ProviderBooking,
  providerBookingQuery,
  rejectBooking,
} from "../api";
import { ownTourPath, providerBookingsPath } from "../paths";
import { useCanSell } from "../use-profile";
import {
  canAccept,
  canCancelTrip,
  canComplete,
  canMarkNoShow,
  providerStatusLabel,
  providerStatusText,
} from "./status";

const NOTE_MAX = 2000;
/** Why the provider declines or cancels. */
const REASON_FIELD = {
  label: "Reason",
  hint: "The traveler reads it.",
  schema: z
    .string()
    .trim()
    .min(1, "Tell the traveler why.")
    .max(NOTE_MAX, `Use at most ${NOTE_MAX} characters.`),
  input: <Textarea rows={3} />,
};
const TEXT_LINK = "text-primary underline underline-offset-4";

export function ProviderBookingPage() {
  const { bookingId = "" } = useParams();
  return (
    <div className="mx-auto max-w-5xl px-4 py-6 sm:px-6 sm:py-8">
      {isUuid(bookingId) ? <Loaded key={bookingId} id={bookingId} /> : <BookingGone />}
    </div>
  );
}

function Loaded({ id }: { id: string }) {
  return (
    <LoadOne query={useQuery(providerBookingQuery(id))} what="booking" gone={<BookingGone />}>
      {(booking) => <BookingDetails booking={booking} />}
    </LoadOne>
  );
}

function BookingGone() {
  useDocumentTitle("Booking not found");
  return (
    <EmptyState
      icon={<SearchX aria-hidden />}
      title="We couldn't find this booking"
      action={
        <Button asChild>
          <Link to={providerBookingsPath()}>See all bookings</Link>
        </Button>
      }
    >
      It may belong to another business, or the address is mistyped.
    </EmptyState>
  );
}

function BookingDetails({ booking }: { booking: ProviderBooking }) {
  useDocumentTitle(`${booking.contact_name}, ${booking.tour.title}`);
  const now = new Date();
  const status = useRef<HTMLDivElement>(null);
  const over = booking.status === "cancelled" || booking.status === "rejected";

  return (
    <>
      <BackLink to={providerBookingsPath()}>Bookings</BackLink>
      <div className="mt-3 flex items-start gap-4 sm:gap-5">
        <DateLeaf date={booking.date} faded={over} />
        <div className="min-w-0">
          <h1 className="text-[clamp(1.35rem,2.5vw,1.75rem)] leading-tight font-bold wrap-anywhere">
            {booking.contact_name}, {formatTravelers(booking.number_of_travelers)}
          </h1>
          <p className="mt-1 wrap-anywhere text-muted-foreground">{booking.tour.title}</p>
          <p className="mt-1 wrap-anywhere">
            <TourStart startsAt={booking.starts_at} timeZone={booking.time_zone} />
          </p>
        </div>
      </div>

      <div className="mt-6 grid gap-5">
        <Card className="p-5 sm:p-6">
          {/* Takes the keyboard focus after an answer, when the buttons are gone. */}
          <div ref={status} tabIndex={-1} className="focus:outline-none">
            <StatusBadge status={booking.status} label={providerStatusLabel(booking)} />
            <p className="mt-3 max-w-prose wrap-anywhere">{providerStatusText(booking, now)}</p>
          </div>
          {booking.traveler_note ? (
            <Quote title={`Note from ${booking.contact_name}`}>{booking.traveler_note}</Quote>
          ) : null}
          {booking.provider_note ? (
            <Quote title="Message to the traveler">{booking.provider_note}</Quote>
          ) : null}
          {booking.cancellation_reason ? (
            <Quote title="Reason for cancelling">{booking.cancellation_reason}</Quote>
          ) : null}
          <Answers booking={booking} now={now} onClosed={() => status.current?.focus()} />
        </Card>

        <TravelerContact booking={booking} now={now} />

        <BookingCancellation booking={booking} />

        <Section title="Details">
          <Details
            rows={[
              [
                "Tour",
                <Link key="tour" to={ownTourPath(booking.tour.id)} className={TEXT_LINK}>
                  {booking.tour.title}
                </Link>,
              ],
              [
                "Date",
                <Link
                  key="date"
                  to={providerBookingsPath({ tour: booking.tour.id, date: booking.date })}
                  className={TEXT_LINK}
                >
                  {formatDate(booking.date)}
                </Link>,
              ],
              ["Starts", formatTourStart(booking.starts_at, booking.time_zone)],
              ["Travelers", formatTravelers(booking.number_of_travelers)],
              ["Price per person", formatPrice(booking.unit_price, booking.currency)],
              ["Total", formatPrice(booking.total_price, booking.currency)],
              ["Requested", formatMoment(booking.created_at)],
              ["Cancelled", booking.cancelled_at ? formatMoment(booking.cancelled_at) : null],
              ["Cancelled by", booking.cancelled_by ? CANCELLED_BY[booking.cancelled_by] : null],
              ["Penalty", penaltyDetail(booking)],
              ["Payment", booking.payment_required ? "Online, on this website" : null],
            ]}
          />
        </Section>
      </div>
    </>
  );
}

/** The windows stay when the booking changes meanwhile, so they can say what happened. */
function Answers({
  booking,
  now,
  onClosed,
}: {
  booking: ProviderBooking;
  now: Date;
  onClosed: () => void;
}) {
  const queryClient = useQueryClient();
  const canSell = useCanSell();
  const shared = {
    backLabel: "Back to the booking",
    onRefused: () => void queryClient.invalidateQueries({ queryKey: ["provider"] }),
    onClosed,
  };
  const keep = (changed: ProviderBooking) => keepProviderBooking(queryClient, changed);
  const what = `${booking.contact_name}, ${formatTravelers(booking.number_of_travelers)}, ${formatTourStart(booking.starts_at, booking.time_zone)}.`;
  const waiting = canSell && booking.status === "pending";
  return (
    <div className="mt-5 flex flex-wrap gap-3 empty:hidden">
      <ActionDialog
        {...shared}
        label="Accept"
        confirmLabel="Accept request"
        button={{ variant: "primary" }}
        offered={waiting && canAccept(booking, now)}
        title="Accept this request?"
        description={
          booking.payment_required
            ? `${what} The traveler then pays online. Once they have, the booking is confirmed and you see their email and phone.`
            : `${what} You then see their email and phone, and expect them on that day.`
        }
        field={{
          name: "note",
          label: "Message to the traveler",
          optional: true,
          hint: "For example where and when you meet.",
          schema: optionalText(NOTE_MAX),
          input: <Textarea rows={3} />,
        }}
        run={async (note) => keep(await acceptBooking(booking.id, note))}
      />
      <ActionDialog
        {...shared}
        label="Decline"
        confirmLabel="Decline request"
        danger
        offered={waiting}
        title="Decline this request?"
        description={`${what} The places become free again, and this can't be undone.`}
        field={{ name: "note", ...REASON_FIELD }}
        run={async (note) => keep(await rejectBooking(booking.id, note))}
      />
      <ActionDialog
        {...shared}
        label="Mark as completed"
        button={{ variant: "primary" }}
        offered={canSell && canComplete(booking, now)}
        title="Mark this booking as completed?"
        description={`${what} Do this once the trip took place. It can't be undone.`}
        run={async () => keep(await completeBooking(booking.id))}
      />
      <ActionDialog
        {...shared}
        label="Mark no-show"
        confirmLabel="Mark as no-show"
        button={{ variant: "outline" }}
        offered={canSell && canMarkNoShow(booking, now)}
        title="Did the traveler not come?"
        description={`${what} The traveler is told, the full price counts as the penalty, and they can report a problem for 14 days if they disagree. Only our team can change it after that.`}
        run={async () => keep(await markNoShow(booking.id))}
      />
      <ActionDialog
        {...shared}
        label="Cancel booking"
        danger
        offered={canSell && canCancelTrip(booking, now)}
        title="Cancel this booking?"
        description={`${what} It costs the traveler nothing${booking.payment_required ? ", and what they paid online goes back to them" : ""}. The places become free again, and this can't be undone.`}
        keepLabel="Keep booking"
        field={{ name: "reason", ...REASON_FIELD }}
        run={async (reason) => keep(await cancelProviderBooking(booking.id, reason))}
      />
    </div>
  );
}

/** The API gives these only once the booking is accepted, and paid if it is paid online. */
function TravelerContact({ booking, now }: { booking: ProviderBooking; now: Date }) {
  const canSell = useCanSell();
  const { contact_email: email, contact_phone: phone } = booking;
  if (!email && !phone) return null;
  return (
    <Section title={`Contact ${booking.contact_name}`}>
      <Details
        rows={[
          [
            "Email",
            email ? (
              <a key="email" className={TEXT_LINK} href={mailto(email)}>
                {email}
              </a>
            ) : null,
          ],
          [
            "Phone",
            phone ? (
              <a key="phone" className={TEXT_LINK} href={`tel:${phone.replace(/[^\d+]/g, "")}`}>
                {phone}
              </a>
            ) : null,
          ],
        ]}
      />
      {canCancelTrip(booking, now) ? (
        <p className="mt-4 text-sm text-muted-foreground">
          {canSell
            ? "If you can't run this trip, tell the traveler first, then cancel the booking."
            : "If you can't run this trip, tell the traveler first. Only our team can cancel it for you now."}
        </p>
      ) : null}
    </Section>
  );
}
