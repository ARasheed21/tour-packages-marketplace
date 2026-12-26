import { useInfiniteQuery, useQuery } from "@tanstack/react-query";

import { FilterTabs } from "@/components/ui/filter-tabs";
import { ListPanel } from "@/components/ui/list-panel";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import type { TourStatus } from "@/features/provider/api";
import { providerQuery, toursQuery } from "../api";
import { AdminList } from "../components/AdminList";
import { NarrowedTo } from "../components/Filters";
import { listPath } from "../paths";
import { useFilters } from "../use-filters";
import { TOUR_COLUMNS } from "../columns";
import { AdminTourRow } from "./AdminTourRow";
import { ADMIN_TOUR_LABEL, ADMIN_TOUR_STATUSES } from "./status";

/** The states with a tab of their own. The others are under "More states". */
const MAIN: readonly TourStatus[] = ["pending_review", "published", "unpublished", "rejected"];

export function AdminToursPage() {
  useDocumentTitle("Tours");
  const { pathWith, oneOf, id } = useFilters();
  const filter = { status: oneOf("status", ADMIN_TOUR_STATUSES), provider: id("provider") };
  const link = (status: TourStatus | null) => ({
    to: pathWith({ status }),
    text: status ? ADMIN_TOUR_LABEL[status] : "All",
    current: status === filter.status,
  });
  return (
    <DashboardShell title="Tours" description="Every tour, whatever state it is in.">
      {filter.provider ? (
        <OfProvider id={filter.provider} all={pathWith({ provider: null })} />
      ) : null}
      <ListPanel>
        {" "}
        <FilterTabs
          label="Filter tours"
          links={[null, ...MAIN].map(link)}
          more={ADMIN_TOUR_STATUSES.filter((status) => !MAIN.includes(status)).map(link)}
        />
        <AdminList
          columns={TOUR_COLUMNS}
          query={useInfiniteQuery(toursQuery(filter))}
          what={["tour", "tours"]}
          narrowed={Boolean(filter.status ?? filter.provider)}
          all={listPath("tours")}
          none="Tours show up here once an approved provider creates one."
        >
          {(tour) => <AdminTourRow tour={tour} columns={TOUR_COLUMNS} />}
        </AdminList>
      </ListPanel>
    </DashboardShell>
  );
}

function OfProvider({ id, all }: { id: string; all: string }) {
  const { data } = useQuery(providerQuery(id));
  return <NarrowedTo to={all}>{`Tours of ${data?.business_name ?? "one provider"}`}</NarrowedTo>;
}
