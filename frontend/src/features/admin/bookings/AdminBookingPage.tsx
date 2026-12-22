import { z } from "zod";

import { ActionDialog } from "@/components/ui/action-dialog";
import { Textarea } from "@/components/ui/input";
import { Quote, Section } from "@/components/ui/section";
import { DateLeaf } from "@/features/bookings/components/DateLeaf";
import { Details } from "@/features/bookings/components/Details";
import { BookingCancellation } from "@/features/bookings/components/BookingCancellation";
import { StatusBadge } from "@/features/bookings/components/StatusBadge";
import { CANCELLED_BY, penaltyDetail } from "@/features/cancellation/terms";
import { formatMoment, formatPrice, formatTourStart, formatTravelers } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";

import { type AdminBooking, bookingQuery, keepOne, updateBooking } from "../api";
import { MailLink, OnePage, OneTitle, Related, StatusCard, TextLink } from "../components/OnePage";
import { listPath, onePath } from "../paths";
import { useDecision } from "../use-decision";
import { BookingPayment } from "./BookingPayment";
import {
  ADMIN_STATUS_LABEL,
  adminBookingText,
  adminCanComplete,
  adminCanMarkNoShow,
} from "./status";

const OPEN: readonly AdminBooking["status"][] = ["pending", "awaiting_payment", "accepted"];

export function AdminBookingPage() {
  return (
    <OnePage
      query={bookingQuery}
      what="booking"
      list={{ to: listPath("bookings"), label: "Bookings" }}
    >
      {(booking) => <Booking booking={booking} />}
    </OnePage>
  );
}

function Booking({ booking }: { booking: AdminBooking }) {
  useDocumentTitle(`${booking.contact_name}, ${booking.tour.title}`);
  const { queryClient, status, dialog } = useDecision();
  const now = new Date();
  const { id, tour, provider, traveler } = booking;
  const open = OPEN.includes(booking.status);
  const over = booking.status === "cancelled" || booking.status === "rejected";
  const keep = (changed: AdminBooking) => keepOne(queryClient, "bookings", changed);

  return (
    <>
      <div className="mt-3 flex items-start gap-4 sm:gap-5">
        <DateLeaf date={booking.date} faded={over} />
        <OneTitle
          title={`${booking.contact_name}, ${formatTravelers(booking.number_of_travelers)}`}
        >
          {tour.title}, {formatTourStart(booking.starts_at, booking.time_zone)}
        </OneTitle>
      </div>
      <div className="grid gap-5">
        <StatusCard
          ref={status}
          badge={<StatusBadge status={booking.status} label={ADMIN_STATUS_LABEL[booking.status]} />}
          text={adminBookingText(booking, now)}
          actions={
            <>
              <ActionDialog
                {...dialog}
                label="Mark as completed"
                button={{ variant: "primary" }}
                offered={adminCanComplete(booking, now)}
                title="Did this trip take place?"
                description="The traveler can then write a review. A problem report ends with it."
                run={async () => keep(await updateBooking(id, { status: "completed" }))}
              />
              <ActionDialog
                {...dialog}
                label="Mark no-show"
                button={{ variant: "outline" }}
                offered={adminCanMarkNoShow(booking, now)}
                title="Did the traveler not come?"
                description="The traveler is told. A problem report ends with it. A booking the traveler has reviewed can't become a no-show."
                run={async () => keep(await updateBooking(id, { status: "no_show" }))}
              />
              <ActionDialog
                {...dialog}
                label="Release hold"
                button={{ variant: "outline" }}
                offered={booking.completion_held}
                title="End the problem report?"
                description="Nothing else changes. An accepted booking then completes by itself again."
                run={async () => keep(await updateBooking(id, { hold: false }))}
              />
              <ActionDialog
                {...dialog}
                label="Cancel booking"
                keepLabel="Keep booking"
                danger
                offered={open}
                title="Cancel this booking?"
                description={`The places become free again. This can't be undone. The traveler owes no penalty${booking.payment_required ? ", and what they paid online goes back to them" : ""}. The traveler and the provider get an email with your reason.`}
                field={{
                  name: "reason",
                  label: "Reason",
                  hint: "The traveler and the provider read it.",
                  schema: z
                    .string()
                    .trim()
                    .min(1, "Write why it is cancelled.")
                    .max(2000, "Use at most 2000 characters."),
                  input: <Textarea rows={3} />,
                }}
                run={async (reason) =>
                  keep(await updateBooking(id, { status: "cancelled", reason }))
                }
              />
            </>
          }
        >
          {booking.completion_hold_note ? (
            <Quote title={`Problem reported by ${booking.contact_name}`}>
              {booking.completion_hold_note}
            </Quote>
          ) : null}
          {booking.traveler_note ? (
            <Quote title={`Note from ${booking.contact_name}`}>{booking.traveler_note}</Quote>
          ) : null}
          {booking.provider_note ? (
            <Quote title="Message to the traveler">{booking.provider_note}</Quote>
          ) : null}
          {booking.cancellation_reason ? (
            <Quote title="Reason for cancelling">{booking.cancellation_reason}</Quote>
          ) : null}
        </StatusCard>

        {booking.payment_required ? <BookingPayment bookingId={id} /> : null}

        <BookingCancellation booking={booking} />

        <Section title="Details">
          <Details
            rows={[
              [
                "Tour",
                <TextLink key="tour" to={onePath("tours", tour.id)}>
                  {tour.title}
                </TextLink>,
              ],
              [
                "Provider",
                <TextLink key="provider" to={onePath("providers", provider.id)}>
                  {provider.business_name}
                </TextLink>,
              ],
              [
                "Traveler",
                <TextLink key="traveler" to={onePath("users", traveler.id)}>
                  {traveler.name}
                </TextLink>,
              ],
              ["Contact name", booking.contact_name],
              ["Contact email", <MailLink key="email" email={booking.contact_email} />],
              ["Contact phone", booking.contact_phone],
              ["Price per person", formatPrice(booking.unit_price, booking.currency)],
              ["Total", formatPrice(booking.total_price, booking.currency)],
              ["Asked on", formatMoment(booking.created_at)],
              ["Cancelled on", booking.cancelled_at ? formatMoment(booking.cancelled_at) : null],
              ["Cancelled by", booking.cancelled_by ? CANCELLED_BY[booking.cancelled_by] : null],
              ["Penalty", penaltyDetail(booking)],
            ]}
          />
        </Section>

        <Related
          links={[
            [listPath("bookings", { tour: tour.id }), "Other bookings of this tour"],
            [listPath("audit-log", { type: "booking", entity: id }), "History"],
          ]}
        />
      </div>
    </>
  );
}
