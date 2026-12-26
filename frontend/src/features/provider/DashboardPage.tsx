import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { CalendarCheck, CheckCircle2, Clock, Eye, Map, Plus, Wallet } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { BarChart } from "@/components/charts/BarChart";
import { Button } from "@/components/ui/button";
import { Panel, PanelLink, PanelRows } from "@/components/ui/panel";
import { StatTile, StatTiles } from "@/components/ui/stat-tiles";
import { EmptyState, LoadError, Skeleton } from "@/components/ui/states";
import { overviewQuery } from "@/features/insights/api";
import { overviewBars } from "@/features/insights/bars";
import { number } from "@/features/insights/labels";
import { formatPrice, formatSoonDate, formatTimeLeft } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { bookingAgendaQuery, type OwnTour, ownToursQuery, type ProviderBooking } from "./api";
import { ProviderBookingRow } from "./bookings/ProviderBookingRow";
import { canAccept, canComplete, utcToday } from "./bookings/status";
import { ApprovalNotice } from "./components/ApprovalNotice";
import { balanceQuery } from "./earnings/api";
import { EARNINGS, INSIGHTS, NEW_TOUR, ownToursPath, providerBookingsPath } from "./paths";
import { OwnTourRow } from "./tours/OwnTourRow";
import { useProfile } from "./use-profile";

/** How many of each are shown before "See all". */
const SHOWN = 5;

export function DashboardPage() {
  useDocumentTitle("Provider dashboard");
  const profile = useProfile();
  const waiting = profile.approval_status === "pending" || profile.approval_status === "rejected";
  return (
    <DashboardShell
      title="Dashboard"
      description={profile.business_name}
      action={
        profile.approval_status === "approved" ? (
          <Button asChild>
            <Link to={NEW_TOUR}>
              <Plus aria-hidden />
              New tour
            </Link>
          </Button>
        ) : undefined
      }
    >
      <div className="grid gap-6">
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
  const trip = next.find((booking) => new Date(booking.starts_at) > now);
  return (
    <>
      <StatTiles label="Your business now">
        <StatTile
          Icon={Clock}
          name="Waiting for you"
          value={toAnswer.length}
          note={waitingNote(toAnswer, now)}
          to={providerBookingsPath({ status: "pending" })}
        />
        <StatTile
          Icon={CalendarCheck}
          name="Trips ahead"
          value={next.length}
          note={
            trip
              ? `Next: ${formatSoonDate(trip.date, now)}`
              : next.length
                ? "On their way now"
                : "None ahead"
          }
          to={providerBookingsPath({ status: "accepted" })}
        />
        <VisitsTile />
        <MoneyTile />
      </StatTiles>
      {nothing && approved ? (
        <p className="flex items-center gap-2.5 font-medium">
          <CheckCircle2 className="size-5 shrink-0 text-success" aria-hidden />
          Nothing needs your answer right now.
        </p>
      ) : null}
      <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="grid min-w-0 gap-6">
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
          <Bookings
            title="Next trips"
            bookings={next}
            all={providerBookingsPath({ status: "accepted" })}
            empty="No accepted bookings ahead yet."
          />
        </div>
        <div className="grid min-w-0 gap-6">
          <Group
            title="Tours that need changes"
            count={toChange.length}
            all={ownToursPath("rejected")}
          >
            {toChange.slice(0, SHOWN).map((tour: OwnTour) => (
              <li key={tour.id}>
                <OwnTourRow tour={tour} heading="h3" />
              </li>
            ))}
          </Group>
          <VisitsChart />
        </div>
      </div>
    </>
  );
}

/** The first deadline that can still be met. `requests` start with the most urgent one. */
function waitingNote(requests: ProviderBooking[], now: Date): string {
  if (requests.length === 0) return "No open requests";
  const first = requests.find((booking) => canAccept(booking, now));
  if (!first) return "Too late to accept";
  const left = first.answer_due_at && formatTimeLeft(first.answer_due_at, now);
  return left ? `First: ${left.toLowerCase()}` : "Answer when you can";
}

/* These load beside the work, which never waits for them. */

function useVisits() {
  return useQuery(overviewQuery("provider", 30));
}

function VisitsTile() {
  const { data, isLoadingError } = useVisits();
  const visits = data?.figures.find(({ name }) => name === "visits")?.value ?? 0;
  return (
    <StatTile
      Icon={Eye}
      name="Visits"
      value={data && number(visits)}
      failed={isLoadingError}
      note="Last 30 days"
      to={INSIGHTS}
    />
  );
}

function MoneyTile() {
  const { data, isLoadingError } = useQuery(balanceQuery);
  return (
    <StatTile
      Icon={Wallet}
      name="Ready for payout"
      value={data && formatPrice(data.ready, data.currency)}
      failed={isLoadingError}
      note={data?.mode === "test" ? "Test mode, no real money" : "From bookings paid online"}
      to={EARNINGS}
    />
  );
}

function VisitsChart() {
  const { data } = useVisits();
  const bars = data ? overviewBars(data, "visits") : [];
  if (bars.every(({ value }) => value === 0)) return null;
  return (
    <Panel title="How many people look" action={<PanelLink to={INSIGHTS}>All insights</PanelLink>}>
      <div className="px-4 pb-5 sm:px-5">
        <BarChart title="Visits, last 30 days" bars={bars} table="on the Insights page" />
      </div>
    </Panel>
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
          <ProviderBookingRow booking={booking} heading="h3" />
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
  if (count === 0 && !empty) return null;
  return (
    <Panel
      title={title}
      action={count > SHOWN ? <PanelLink to={all}>{`See all ${count}`}</PanelLink> : null}
    >
      {count === 0 ? (
        <p className="px-4 pb-5 text-sm text-muted-foreground sm:px-5">{empty}</p>
      ) : (
        <PanelRows>{children}</PanelRows>
      )}
    </Panel>
  );
}

/** The button is at the top of the page. */
function FirstTour() {
  return (
    <EmptyState icon={<Map aria-hidden />} title="Create your first tour">
      Describe it, add photos and dates, and send it for review. Once our team has approved it,
      travelers can book it and their requests show up here.
    </EmptyState>
  );
}
