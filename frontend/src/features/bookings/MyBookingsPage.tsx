import { keepPreviousData, useInfiniteQuery } from "@tanstack/react-query";
import { CalendarCheck, SearchX } from "lucide-react";
import { useEffect, useRef } from "react";
import { Link, useSearchParams } from "react-router";

import { Button } from "@/components/ui/button";
import { EmptyState, LoadError, Skeleton } from "@/components/ui/states";
import { cn } from "@/lib/cn";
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
      <StatusFilter current={status} />
      <BookingList status={status} />
    </DashboardShell>
  );
}

function StatusFilter({ current }: { current: BookingStatus | null }) {
  return (
    <nav aria-label="Filter bookings" className="mb-5">
      <ul className="flex flex-wrap gap-2">
        {[null, ...STATUSES].map((status) => (
          <li key={status ?? "all"}>
            <Link
              to={bookingsPath(status)}
              preventScrollReset
              aria-current={status === current ? "page" : undefined}
              className={cn(
                "inline-flex h-10 items-center rounded-full border px-4 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2",
                status === current
                  ? "border-primary bg-primary text-primary-foreground"
                  : "border-input bg-surface text-foreground hover:border-primary",
              )}
            >
              {status ? STATUS_LABEL[status] : "All"}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}

function BookingList({ status }: { status: BookingStatus | null }) {
  const query = useInfiniteQuery({
    ...bookingsQuery(status),
    // The old list stays, dimmed, until the new one arrives.
    placeholderData: keepPreviousData,
  });
  const bookings = query.data?.pages.flatMap((page) => page.items) ?? [];

  // After "Load more" the button moves or disappears. The keyboard carries on at the new bookings.
  const list = useRef<HTMLUListElement>(null);
  const focusAt = useRef<number | null>(null);
  useEffect(() => {
    if (focusAt.current === null || bookings.length <= focusAt.current) return;
    list.current?.children[focusAt.current]?.querySelector("a")?.focus();
    focusAt.current = null;
  }, [bookings.length]);

  if (query.isPending) {
    return (
      <div role="status" className="grid gap-4">
        <span className="sr-only">Loading your bookings</span>
        {[0, 1, 2].map((i) => (
          <Skeleton key={i} className="h-32 rounded-card" />
        ))}
      </div>
    );
  }
  if (query.isError && bookings.length === 0) {
    return (
      <LoadError
        title="Your bookings didn't load"
        error={query.error}
        retrying={query.isFetching}
        onRetry={() => void query.refetch()}
      />
    );
  }
  if (bookings.length === 0 && !query.isPlaceholderData) {
    return status ? (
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
  }
  return (
    <div aria-busy={query.isPlaceholderData}>
      <ul
        ref={list}
        className={cn("grid gap-4 transition-opacity", query.isPlaceholderData && "opacity-50")}
      >
        {bookings.map((booking) => (
          <li key={booking.id}>
            <BookingCard booking={booking} />
          </li>
        ))}
      </ul>
      {query.isFetchNextPageError ? (
        <LoadError
          className="mt-6"
          title="The next bookings didn't load"
          error={query.error}
          retrying={query.isFetchingNextPage}
          onRetry={() => void query.fetchNextPage()}
        />
      ) : query.hasNextPage ? (
        <div className="mt-8 flex justify-center">
          <Button
            variant="outline"
            loading={query.isFetchingNextPage}
            onClick={() => {
              focusAt.current = bookings.length;
              void query.fetchNextPage();
            }}
          >
            Load more bookings
          </Button>
        </div>
      ) : null}
    </div>
  );
}
