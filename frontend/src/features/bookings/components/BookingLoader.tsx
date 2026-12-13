import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, SearchX } from "lucide-react";
import type { ReactNode } from "react";
import { Link, useParams } from "react-router";

import { ApiError } from "@/api/errors";
import { Button } from "@/components/ui/button";
import { EmptyState, LoadError, Skeleton } from "@/components/ui/states";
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
  const booking = useQuery(bookingQuery(id));
  if (booking.isPending) {
    return (
      <div role="status">
        <span className="sr-only">Loading your booking</span>
        <Skeleton className="h-8 w-2/3" />
        <Skeleton className="mt-6 h-32 rounded-card" />
        <Skeleton className="mt-6 h-64 rounded-card" />
      </div>
    );
  }
  // Somebody else's booking looks the same as one that never existed.
  if (booking.error instanceof ApiError && booking.error.status === 404) return <BookingGone />;
  if (booking.isLoadingError) {
    return (
      <LoadError
        title="Your booking didn't load"
        error={booking.error}
        retrying={booking.isFetching}
        onRetry={() => void booking.refetch()}
      />
    );
  }
  return children(booking.data);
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
  return (
    <Link
      to={bookingsPath()}
      className="inline-flex items-center gap-1 rounded-control py-1 text-sm font-semibold text-primary underline-offset-4 hover:underline"
    >
      <ChevronLeft className="size-4" aria-hidden />
      My bookings
    </Link>
  );
}
