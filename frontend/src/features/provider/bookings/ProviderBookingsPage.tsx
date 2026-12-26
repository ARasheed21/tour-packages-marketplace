import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { CalendarCheck, SearchX, X } from "lucide-react";
import { Link, useSearchParams } from "react-router";

import { Button } from "@/components/ui/button";
import { FilterTabs } from "@/components/ui/filter-tabs";
import { InfiniteList } from "@/components/ui/infinite-list";
import { ListPanel } from "@/components/ui/list-panel";
import { EmptyState } from "@/components/ui/states";
import type { BookingStatus } from "@/features/bookings/api";
import { readStatus, STATUSES } from "@/features/bookings/status";
import { formatDate, readDay } from "@/lib/format";
import { isUuid } from "@/lib/uuid";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { type BookingFilter, ownTourQuery, providerBookingsQuery } from "../api";
import { ownToursPath, providerBookingsPath } from "../paths";
import { BOOKING_COLUMNS } from "../columns";
import { ProviderBookingRow } from "./ProviderBookingRow";
import { PROVIDER_STATUS_LABEL } from "./status";

/** The states with a tab of their own. The others are under "More states". */
const MAIN: readonly BookingStatus[] = ["pending", "accepted", "completed"];

export function ProviderBookingsPage() {
  useDocumentTitle("Bookings");
  const [params] = useSearchParams();
  const tour = params.get("tour");
  const filter: BookingFilter = {
    status: readStatus(params.get("status")),
    tour: tour && isUuid(tour) ? tour : null,
    date: readDay(params.get("date")),
  };
  const link = (status: BookingStatus | null) => ({
    to: providerBookingsPath({ ...filter, status }),
    text: status ? PROVIDER_STATUS_LABEL[status] : "All",
    current: status === filter.status,
  });
  return (
    <DashboardShell title="Bookings" description="Requests and trips of your tours, newest first.">
      <NarrowedTo filter={filter} />
      <ListPanel>
        <FilterTabs
          label="Filter bookings"
          links={[null, ...MAIN].map(link)}
          more={STATUSES.filter((status) => !MAIN.includes(status)).map(link)}
        />
        <BookingList filter={filter} />
      </ListPanel>
    </DashboardShell>
  );
}

/** The tour and date somebody came here for, and the way out of them. */
function NarrowedTo({ filter }: { filter: BookingFilter }) {
  const tour = useQuery({ ...ownTourQuery(filter.tour ?? ""), enabled: filter.tour !== null });
  if (!filter.tour && !filter.date) return null;
  const name = filter.tour ? (tour.data?.title ?? "One tour") : "All tours";
  return (
    <p className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-button bg-primary-soft px-4 py-2.5 text-sm">
      <span className="font-medium wrap-anywhere">
        {name}
        {filter.date ? `, ${formatDate(filter.date)}` : ""}
      </span>
      <Link
        to={providerBookingsPath({ status: filter.status })}
        className="inline-flex items-center gap-1 rounded-control font-semibold text-primary underline-offset-4 hover:underline"
      >
        <X className="size-4" aria-hidden />
        Show all tours and dates
      </Link>
    </p>
  );
}

function BookingList({ filter }: { filter: BookingFilter }) {
  const query = useInfiniteQuery({
    ...providerBookingsQuery(filter),
    // The old list stays, dimmed, until the new one arrives.
    placeholderData: keepPreviousData,
  });
  const narrowed = filter.status ?? filter.tour ?? filter.date;
  const empty = narrowed ? (
    <EmptyState
      icon={<SearchX aria-hidden />}
      title="No bookings here"
      action={
        <Button asChild variant="outline">
          <Link to={providerBookingsPath()}>Show all bookings</Link>
        </Button>
      }
    >
      No booking matches what you chose.
    </EmptyState>
  ) : (
    <EmptyState
      icon={<CalendarCheck aria-hidden />}
      title="No bookings yet"
      action={
        <Button asChild>
          <Link to={ownToursPath()}>See my tours</Link>
        </Button>
      }
    >
      Travelers can ask for places on tours that are live and have open dates.
    </EmptyState>
  );
  return (
    <InfiniteList query={query} what="bookings" empty={empty} columns={BOOKING_COLUMNS}>
      {(booking) => <ProviderBookingRow booking={booking} columns={BOOKING_COLUMNS} />}
    </InfiniteList>
  );
}
