import { keepPreviousData, useInfiniteQuery } from "@tanstack/react-query";
import { CalendarCheck, SearchX } from "lucide-react";
import { Link, useSearchParams } from "react-router";

import { Button } from "@/components/ui/button";
import { FilterLinks } from "@/components/ui/filter-links";
import { InfiniteList } from "@/components/ui/infinite-list";
import { EmptyState } from "@/components/ui/states";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { type BookingStatus, bookingsQuery } from "./api";
import { BookingCard } from "./components/BookingCard";
import { bookingsPath } from "./paths";
import { readStatus, STATUS_LABEL, STATUSES } from "./status";

export function MyBookingsPage() {
  useDocumentTitle("My bookings");
  const [params] = useSearchParams();
  const status = readStatus(params.get("status"));
  return (
    <DashboardShell
      title="My bookings"
      description="Your booking requests and trips, newest first."
    >
      <FilterLinks
        label="Filter bookings"
        links={[null, ...STATUSES].map((value) => ({
          to: bookingsPath(value),
          text: value ? STATUS_LABEL[value] : "All",
          current: value === status,
        }))}
      />
      <BookingList status={status} />
    </DashboardShell>
  );
}

function BookingList({ status }: { status: BookingStatus | null }) {
  const query = useInfiniteQuery({
    ...bookingsQuery(status),
    // The old list stays, dimmed, until the new one arrives.
    placeholderData: keepPreviousData,
  });
  const empty = status ? (
    <EmptyState
      icon={<SearchX aria-hidden />}
      title="No bookings here"
      action={
        <Button asChild variant="outline">
          <Link to={bookingsPath()}>Show all bookings</Link>
        </Button>
      }
    >
      None of your bookings has the status "{STATUS_LABEL[status]}".
    </EmptyState>
  ) : (
    <EmptyState
      icon={<CalendarCheck aria-hidden />}
      title="No bookings yet"
      action={
        <Button asChild>
          <Link to="/tours">Find a tour</Link>
        </Button>
      }
    >
      Choose a tour and a date, and send a request. It will be listed here.
    </EmptyState>
  );
  return (
    <InfiniteList query={query} what="bookings" empty={empty}>
      {(booking) => <BookingCard booking={booking} />}
    </InfiniteList>
  );
}
