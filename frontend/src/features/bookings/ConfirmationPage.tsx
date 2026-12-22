import { CheckCircle2 } from "lucide-react";
import { Link, Navigate } from "react-router";

import { useAuth } from "@/auth/AuthContext";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { TourStart } from "@/components/time/tour-start";
import { formatMoment, formatPrice, formatTravelers } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";

import type { Booking } from "./api";
import { BookingLoader } from "./components/BookingLoader";
import { DateLeaf } from "./components/DateLeaf";
import { bookingPath, bookingsPath } from "./paths";
import { cancelRule } from "./status";

export function ConfirmationPage() {
  return (
    <BookingLoader>
      {(booking) =>
        // Opened again after an answer: the booking's own page tells the whole story.
        booking.status === "pending" ? (
          <Confirmation booking={booking} />
        ) : (
          <Navigate to={bookingPath(booking.id)} replace />
        )
      }
    </BookingLoader>
  );
}

function Confirmation({ booking }: { booking: Booking }) {
  useDocumentTitle("Request sent");
  const { user } = useAuth();
  const provider = booking.provider.business_name;
  const steps = [
    booking.answer_due_at
      ? `${provider} has until ${formatMoment(booking.answer_due_at)} to answer. Your places are held until then.`
      : `${provider} answers your request. Your places are held until then.`,
    // Answers go to the account's address, whatever contact address was typed.
    `We email the answer to ${user?.email ?? "you"}. You also see it in My bookings.`,
    ...(booking.payment_required
      ? [
          "Once they accept, you pay online to confirm the booking. The email has the link and says until when.",
        ]
      : []),
    `Changed your mind? ${cancelRule(booking, new Date()) ?? ""}`,
  ];
  return (
    <div className="mx-auto max-w-2xl">
      <div className="text-center">
        <CheckCircle2 className="mx-auto size-12 text-success" strokeWidth={1.5} aria-hidden />
        <h1 className="mt-3 text-[clamp(1.5rem,3vw,2rem)] leading-tight font-bold">
          Your request is sent
        </h1>
        <p className="mt-2 text-muted-foreground">
          Nothing is booked until the provider accepts
          {booking.payment_required ? " and you have paid" : ""}.
        </p>
      </div>

      <Card className="mt-6 flex items-center gap-4 p-5">
        <DateLeaf date={booking.date} />
        <div className="min-w-0">
          <p className="font-semibold wrap-anywhere text-heading">{booking.tour.title}</p>
          <p className="mt-0.5 text-sm">{formatTravelers(booking.number_of_travelers)}</p>
          <p className="mt-0.5 text-sm">
            <TourStart startsAt={booking.starts_at} timeZone={booking.time_zone} />
          </p>
          <p className="mt-0.5 text-sm font-semibold text-accent-text">
            {formatPrice(booking.total_price, booking.currency)}
          </p>
        </div>
      </Card>

      <h2 className="mt-8 text-lg font-semibold">What happens next</h2>
      <ul className="mt-3 grid list-disc gap-2 pl-5 marker:text-accent-deep">
        {steps.map((step) => (
          <li key={step} className="wrap-anywhere">
            {step}
          </li>
        ))}
      </ul>

      <div className="mt-8 flex flex-wrap gap-3">
        <Button asChild>
          <Link to={bookingPath(booking.id)}>View booking</Link>
        </Button>
        <Button asChild variant="outline">
          <Link to={bookingsPath()}>My bookings</Link>
        </Button>
      </div>
    </div>
  );
}
