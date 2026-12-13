import { useQuery } from "@tanstack/react-query";
import { SearchX } from "lucide-react";
import type { ReactNode } from "react";
import { Link, useParams } from "react-router";

import { BackLink } from "@/components/ui/back-link";
import { Button } from "@/components/ui/button";
import { LoadOne } from "@/components/ui/load-one";
import { EmptyState } from "@/components/ui/states";
import { isUuid } from "@/lib/uuid";
import { useDocumentTitle } from "@/lib/use-document-title";

import { type Booking, bookingQuery } from "../api";
import { bookingsPath } from "../paths";

/** Loads the booking named in the address, and shows what went wrong when it can't. */
export function BookingLoader({ children }: { children: (booking: Booking) => ReactNode }) {
  const { bookingId = "" } = useParams();
  return (
    <div className="mx-auto max-w-5xl px-4 py-6 sm:px-6 sm:py-8">
      {isUuid(bookingId) ? (
        <Loaded key={bookingId} id={bookingId}>
          {children}
        </Loaded>
      ) : (
        <BookingGone />
      )}
    </div>
  );
}

function Loaded({ id, children }: { id: string; children: (booking: Booking) => ReactNode }) {
  return (
    <LoadOne query={useQuery(bookingQuery(id))} what="booking" gone={<BookingGone />}>
      {children}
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
          <Link to={bookingsPath()}>See my bookings</Link>
        </Button>
      }
    >
      It may belong to another account, or the address is mistyped.
    </EmptyState>
  );
}

export function BackToBookings() {
  return <BackLink to={bookingsPath()}>My bookings</BackLink>;
}
