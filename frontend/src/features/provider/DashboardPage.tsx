import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { CheckCircle2, Map } from "lucide-react";
import { type ReactNode, useId } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { EmptyState, LoadError, Skeleton } from "@/components/ui/states";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { bookingAgendaQuery, type OwnTour, ownToursQuery, type ProviderBooking } from "./api";
import { ProviderBookingRow } from "./bookings/ProviderBookingRow";
import { canComplete, utcToday } from "./bookings/status";
import { ApprovalNotice } from "./components/ApprovalNotice";
import { NEW_TOUR, ownToursPath, providerBookingsPath } from "./paths";
import { OwnTourRow } from "./tours/OwnTourRow";
import { useProfile } from "./use-profile";

/** How many of each are shown before "See all". */
const SHOWN = 5;

export function DashboardPage() {
  useDocumentTitle("Provider dashboard");
  const profile = useProfile();
  const waiting = profile.approval_status === "pending" || profile.approval_status === "rejected";
  return (
    <DashboardShell title="Provider dashboard" description={profile.business_name}>
      <div className="grid gap-8">
        <ApprovalNotice profile={profile} />
        {waiting ? null : <Agenda approved={profile.approval_status === "approved"} />}
      </div>
    </DashboardShell>
  );
}

function byStart(a: ProviderBooking, b: ProviderBooking): number {
  return a.starts_at.localeCompare(b.starts_at);
}

/** A UTC calendar day a number of days away. */
function dayFrom(now: Date, days: number): string {
  return utcToday(new Date(now.getTime() + days * 24 * 60 * 60 * 1000));
}

/** The first request to run out comes first. */
function byDeadline(a: ProviderBooking, b: ProviderBooking): number {
  return (a.answer_due_at ?? "").localeCompare(b.answer_due_at ?? "");
}

/** What needs the provider, the most urgent first, and then the trips ahead. */
function Agenda({ approved }: { approved: boolean }) {
  const now = new Date();
  // Tour dates are local days, up to a day off UTC, so both lists overlap by two days
  // and the start time decides which side a trip is on.
  const requests = useQuery(bookingAgendaQuery("pending"));
  const finished = useQuery(bookingAgendaQuery("accepted", { date_to: dayFrom(now, 1) }));
  const ahead = useQuery(bookingAgendaQuery("accepted", { date_from: dayFrom(now, -1) }));
  const tours = useInfiniteQuery(ownToursQuery(null));
  const rejected = useInfiniteQuery(ownToursQuery("rejected"));
  const queries = [requests, finished, ahead, tours, rejected];

  const failed = queries.find((query) => query.isLoadingError);
  if (failed) {
    return (
      <LoadError
        title="Your dashboard didn't load"
        error={failed.error}
        retrying={queries.some((query) => query.isFetching)}
        onRetry={() => {
          for (const query of queries) if (query.isError) void query.refetch();
        }}
      />
    );
  }
  if (!requests.data || !finished.data || !ahead.data || !tours.data || !rejected.data) {
    return (
      <div role="status" className="grid gap-4">
        <span className="sr-only">Loading your dashboard</span>
        <Skeleton className="h-32 rounded-card" />
        <Skeleton className="h-32 rounded-card" />
      </div>
    );
  }

  const ownTours = tours.data.pages.flatMap((page) => page.items);
  if (ownTours.length === 0) return approved ? <FirstTour /> : null;

  const toChange = rejected.data.pages.flatMap((page) => page.items);
  const toAnswer = requests.data.toSorted(byDeadline);
  const toComplete = finished.data.filter((booking) => canComplete(booking, now)).toSorted(byStart);
  const next = ahead.data.filter((booking) => !canComplete(booking, now)).toSorted(byStart);
  const nothing = toAnswer.length + toComplete.length + toChange.length === 0;
  return (
    <>
      {nothing && approved ? (
        <p className="flex items-center gap-2.5 font-medium">
          <CheckCircle2 className="size-5 shrink-0 text-success" aria-hidden />
          Nothing needs your answer right now.
        </p>
      ) : null}
      <Bookings
        title="Waiting for your answer"
        bookings={toAnswer}
        all={providerBookingsPath({ status: "pending" })}
      />
      <Bookings
        title="Trips to mark as completed"
        bookings={toComplete}
        all={providerBookingsPath({ status: "accepted" })}
      />
      <Group title="Tours that need changes" count={toChange.length} all={ownToursPath("rejected")}>
        {toChange.slice(0, SHOWN).map((tour: OwnTour) => (
          <li key={tour.id}>
            <OwnTourRow tour={tour} />
          </li>
        ))}
      </Group>
      <Bookings
        title="Next trips"
        bookings={next}
        all={providerBookingsPath({ status: "accepted" })}
        empty="No accepted bookings ahead yet."
      />
    </>
  );
}

function Bookings({
  title,
  bookings,
  all,
  empty,
}: {
  title: string;
  bookings: ProviderBooking[];
  all: string;
  empty?: string;
}) {
  return (
    <Group title={title} count={bookings.length} all={all} empty={empty}>
      {bookings.slice(0, SHOWN).map((booking) => (
        <li key={booking.id}>
          <ProviderBookingRow booking={booking} />
        </li>
      ))}
    </Group>
  );
}

function Group({
  title,
  count,
  all,
  empty,
  children,
}: {
  title: string;
  count: number;
  /** Where the rest is, when there are more than fit here. */
  all: string;
  /** Said instead of leaving the group out when there is nothing in it. */
  empty?: string;
  children: ReactNode;
}) {
  const id = useId();
  if (count === 0 && !empty) return null;
  return (
    <section aria-labelledby={id}>
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-4">
        <h2 id={id} className="text-lg font-semibold">
          {title}
        </h2>
        {count > SHOWN ? (
          <Link
            to={all}
            className="rounded-control text-sm font-semibold text-primary underline-offset-4 hover:underline"
          >
            See all
          </Link>
        ) : null}
      </div>
      {count === 0 ? (
        <p className="text-sm text-muted-foreground">{empty}</p>
      ) : (
        <ul className="grid gap-4">{children}</ul>
      )}
    </section>
  );
}

function FirstTour() {
  return (
    <EmptyState
      icon={<Map aria-hidden />}
      title="Create your first tour"
      action={
        <Button asChild>
          <Link to={NEW_TOUR}>New tour</Link>
        </Button>
      }
    >
      Describe it, add photos and dates, and send it for review. Once our team has approved it,
      travelers can book it and their requests show up here.
    </EmptyState>
  );
}
