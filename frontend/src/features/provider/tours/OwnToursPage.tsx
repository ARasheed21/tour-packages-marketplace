import { keepPreviousData, useInfiniteQuery } from "@tanstack/react-query";
import { Map, Plus, SearchX } from "lucide-react";
import { Link, useSearchParams } from "react-router";

import { Button } from "@/components/ui/button";
import { FilterLinks } from "@/components/ui/filter-links";
import { InfiniteList } from "@/components/ui/infinite-list";
import { EmptyState } from "@/components/ui/states";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { ownToursQuery, type TourStatus } from "../api";
import { NEW_TOUR, ownToursPath } from "../paths";
import { useCanSell } from "../use-profile";
import { OwnTourRow } from "./OwnTourRow";
import { readTourStatus, TOUR_STATUS_LABEL, TOUR_STATUSES } from "./status";

export function OwnToursPage() {
  useDocumentTitle("My tours");
  const [params] = useSearchParams();
  const status = readTourStatus(params.get("status"));
  const canSell = useCanSell();
  return (
    <DashboardShell
      title="My tours"
      description="Drafts and live tours, newest first."
      action={canSell ? <NewTourButton /> : undefined}
    >
      <FilterLinks
        label="Filter tours"
        links={[null, ...TOUR_STATUSES].map((value) => ({
          to: ownToursPath(value),
          text: value ? TOUR_STATUS_LABEL[value] : "All",
          current: value === status,
        }))}
      />
      <TourList status={status} />
    </DashboardShell>
  );
}

function NewTourButton() {
  return (
    <Button asChild>
      <Link to={NEW_TOUR}>
        <Plus aria-hidden />
        New tour
      </Link>
    </Button>
  );
}

function TourList({ status }: { status: TourStatus | null }) {
  const query = useInfiniteQuery({
    ...ownToursQuery(status),
    // The old list stays, dimmed, until the new one arrives.
    placeholderData: keepPreviousData,
  });
  const empty = status ? (
    <EmptyState
      icon={<SearchX aria-hidden />}
      title="No tours here"
      action={
        <Button asChild variant="outline">
          <Link to={ownToursPath()}>Show all tours</Link>
        </Button>
      }
    >
      None of your tours has the status "{TOUR_STATUS_LABEL[status]}".
    </EmptyState>
  ) : (
    <EmptyState icon={<Map aria-hidden />} title="No tours yet">
      Start with a name. You can fill in the rest step by step, and only you see it until our team
      has approved it.
    </EmptyState>
  );
  return (
    <InfiniteList query={query} what="tours" empty={empty}>
      {(tour) => <OwnTourRow tour={tour} />}
    </InfiniteList>
  );
}
