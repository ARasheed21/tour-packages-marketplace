import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { CheckCircle2 } from "lucide-react";
import { type ReactNode, useId } from "react";
import { Link } from "react-router";

import { Card } from "@/components/ui/card";
import { LoadError, Skeleton } from "@/components/ui/states";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import {
  type AdminPage,
  bookingCountQuery,
  paymentsToSolveQuery,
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
    <DashboardShell title="Admin dashboard" description="What waits for your decision.">
      <div className="grid items-start gap-8 lg:grid-cols-[minmax(0,1fr)_18rem]">
        <Waiting />
        <Totals />
      </div>
    </DashboardShell>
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
    <div className="grid gap-8">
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
  const id = useId();
  if (page.total === 0) return null;
  const shown = items.slice(0, SHOWN);
  return (
    <section aria-labelledby={id}>
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-4">
        <h2 id={id} className="text-lg font-semibold">
          {title} ({page.total})
        </h2>
        {page.total > shown.length ? (
          <Link
            to={all}
            className="rounded-control text-sm font-semibold text-primary underline-offset-4 hover:underline"
          >
            See all {page.total} {what}
          </Link>
        ) : null}
      </div>
      <ul className="grid gap-4">
        {shown.map((item) => (
          <li key={item.id} className="min-w-0">
            {children(item)}
          </li>
        ))}
      </ul>
    </section>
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
  {
    query: paymentsToSolveQuery,
    text: "payments that need attention",
    to: listPath("payments", { show: "attention" }),
  },
  {
    query: payoutsToSolveQuery,
    text: "payouts that need attention",
    to: listPath("payouts", { show: "attention" }),
  },
  { query: userCountQuery, text: "users", to: listPath("users") },
];

function Totals() {
  const id = useId();
  return (
    <section aria-labelledby={id}>
      <Card className="p-5">
        <h2 id={id} className="text-lg font-semibold">
          The marketplace now
        </h2>
        <ul className="mt-2 divide-y divide-border">
          {TOTALS.map((total) => (
            <Total key={total.text} {...total} />
          ))}
        </ul>
      </Card>
    </section>
  );
}

function Total({ query, text, to }: (typeof TOTALS)[number]) {
  const { data } = useQuery(query);
  return (
    <li>
      <Link
        to={to}
        className="flex flex-row-reverse items-baseline justify-between gap-3 rounded-control py-2.5 text-sm hover:text-primary focus-visible:outline-2"
      >
        {/* A number that didn't load is no reason to hide the link. */}
        <span className="text-xl font-bold text-primary">{data?.toLocaleString("en-US")}</span>{" "}
        <span>{text}</span>
      </Link>
    </li>
  );
}
