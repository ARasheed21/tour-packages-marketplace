import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import {
  CheckCircle2,
  ClipboardCheck,
  CreditCard,
  Landmark,
  type LucideIcon,
  Store,
} from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { Panel, PanelLink, PanelRows } from "@/components/ui/panel";
import { StatTile, StatTiles } from "@/components/ui/stat-tiles";
import { LoadError, Skeleton } from "@/components/ui/states";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import {
  type AdminPage,
  bookingCountQuery,
  paymentsToSolveQuery,
  providerCountQuery,
  providersQuery,
  tourCountQuery,
  toursQuery,
  userCountQuery,
} from "./api";
import { listPath } from "./paths";
import { payoutsToSolveQuery } from "./payouts/api";
import { ProviderRow } from "./providers/ProviderRow";
import { AdminTourRow } from "./tours/AdminTourRow";

/** How many of each are shown before "See all". */
const SHOWN = 5;

export function AdminDashboardPage() {
  useDocumentTitle("Admin dashboard");
  return (
    <DashboardShell title="Dashboard" description="What waits for your decision.">
      <div className="grid gap-6">
        <Decisions />
        <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_20rem]">
          <Waiting />
          <Totals />
        </div>
      </div>
    </DashboardShell>
  );
}

/** One number that asks for a decision, and the way to it. */
function Decision({
  query,
  todo,
  ...tile
}: {
  query: ReturnType<typeof tourCountQuery>;
  Icon: LucideIcon;
  name: string;
  /** Said while there are any. */
  todo: string;
  to: string;
}) {
  const { data, isLoadingError } = useQuery(query);
  return (
    <StatTile
      {...tile}
      value={data?.toLocaleString("en-US")}
      failed={isLoadingError}
      note={data === 0 ? "Nothing to do" : todo}
    />
  );
}

function Decisions() {
  return (
    <StatTiles label="Waiting for a decision">
      <Decision
        query={tourCountQuery("pending_review")}
        Icon={ClipboardCheck}
        name="Tours to review"
        todo="Sent by providers"
        to={listPath("tours", { status: "pending_review" })}
      />
      <Decision
        query={providerCountQuery("pending")}
        Icon={Store}
        name="New providers"
        todo="Waiting for approval"
        to={listPath("providers", { status: "pending" })}
      />
      <Decision
        query={paymentsToSolveQuery}
        Icon={CreditCard}
        name="Payments to check"
        todo="Need attention"
        to={listPath("payments", { show: "attention" })}
      />
      <Decision
        query={payoutsToSolveQuery}
        Icon={Landmark}
        name="Payouts to check"
        todo="Need attention"
        to={listPath("payouts", { show: "attention" })}
      />
    </StatTiles>
  );
}

function Waiting() {
  const providers = useInfiniteQuery(providersQuery({ status: "pending", q: null }));
  const tours = useInfiniteQuery(toursQuery({ status: "pending_review", provider: null }));
  const queries = [providers, tours];
  const failed = queries.find((query) => query.isLoadingError);
  if (failed) {
    return (
      <LoadError
        title="The dashboard didn't load"
        error={failed.error}
        retrying={queries.some((query) => query.isFetching)}
        onRetry={() => {
          for (const query of queries) if (query.isError) void query.refetch();
        }}
      />
    );
  }
  const [firstProviders, firstTours] = [providers.data?.pages[0], tours.data?.pages[0]];
  if (!firstProviders || !firstTours) {
    return (
      <div role="status" className="grid gap-4">
        <span className="sr-only">Loading the dashboard</span>
        <Skeleton className="h-32 rounded-card" />
        <Skeleton className="h-32 rounded-card" />
      </div>
    );
  }
  if (firstProviders.page.total + firstTours.page.total === 0) {
    return (
      <p className="flex items-center gap-2.5 font-medium">
        <CheckCircle2 className="size-5 shrink-0 text-success" aria-hidden />
        Nothing is waiting for you.
      </p>
    );
  }
  return (
    <div className="grid min-w-0 gap-6">
      <Queue
        title="Providers waiting for approval"
        what="providers"
        first={firstProviders}
        all={listPath("providers", { status: "pending" })}
      >
        {(provider) => <ProviderRow provider={provider} heading="h3" />}
      </Queue>
      <Queue
        title="Tours to review"
        what="tours"
        first={firstTours}
        all={listPath("tours", { status: "pending_review" })}
      >
        {(tour) => <AdminTourRow tour={tour} heading="h3" />}
      </Queue>
    </div>
  );
}

function Queue<T extends { id: string }>({
  title,
  what,
  first: { items, page },
  all,
  children,
}: {
  title: string;
  what: string;
  first: AdminPage<T>;
  all: string;
  children: (item: T) => ReactNode;
}) {
  if (page.total === 0) return null;
  const shown = items.slice(0, SHOWN);
  return (
    <Panel
      title={`${title} (${page.total})`}
      action={
        page.total > shown.length ? (
          <PanelLink to={all}>{`See all ${page.total} ${what}`}</PanelLink>
        ) : null
      }
    >
      <PanelRows>
        {shown.map((item) => (
          <li key={item.id}>{children(item)}</li>
        ))}
      </PanelRows>
    </Panel>
  );
}

const TOTALS = [
  {
    query: tourCountQuery("published"),
    text: "live tours",
    to: listPath("tours", { status: "published" }),
  },
  {
    query: bookingCountQuery("pending"),
    text: "requests without an answer",
    to: listPath("bookings", { status: "pending" }),
  },
  {
    query: bookingCountQuery("awaiting_payment"),
    text: "bookings to be paid",
    to: listPath("bookings", { status: "awaiting_payment" }),
  },
  {
    query: bookingCountQuery("accepted"),
    text: "accepted bookings",
    to: listPath("bookings", { status: "accepted" }),
  },
  { query: userCountQuery, text: "users", to: listPath("users") },
];

function Totals() {
  return (
    <Panel title="The marketplace now">
      <PanelRows>
        {TOTALS.map((total) => (
          <Total key={total.text} {...total} />
        ))}
      </PanelRows>
    </Panel>
  );
}

function Total({ query, text, to }: (typeof TOTALS)[number]) {
  const { data } = useQuery(query);
  return (
    <li>
      <Link
        to={to}
        className="flex flex-row-reverse items-baseline justify-between gap-3 px-4 py-2.5 text-sm transition-colors hover:bg-surface-muted hover:text-primary focus-visible:outline-2 focus-visible:-outline-offset-2 sm:px-5"
      >
        {/* A number that didn't load is no reason to hide the link. */}
        <span className="text-lg font-bold text-primary">{data?.toLocaleString("en-US")}</span>{" "}
        <span className="inline-block first-letter:uppercase">{text}</span>
      </Link>
    </li>
  );
}
