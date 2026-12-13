import { useInfiniteQuery, useQuery } from "@tanstack/react-query";

import { FilterLinks } from "@/components/ui/filter-links";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { providerQuery, toursQuery } from "../api";
import { AdminList } from "../components/AdminList";
import { NarrowedTo } from "../components/Filters";
import { listPath } from "../paths";
import { useFilters } from "../use-filters";
import { AdminTourRow } from "./AdminTourRow";
import { ADMIN_TOUR_LABEL, ADMIN_TOUR_STATUSES } from "./status";

export function AdminToursPage() {
  useDocumentTitle("Tours");
  const { pathWith, oneOf, id } = useFilters();
  const filter = { status: oneOf("status", ADMIN_TOUR_STATUSES), provider: id("provider") };
  return (
    <DashboardShell title="Tours" description="Every tour, whatever state it is in.">
      {filter.provider ? (
        <OfProvider id={filter.provider} all={pathWith({ provider: null })} />
      ) : null}
      <FilterLinks
        label="Filter tours"
        links={[null, ...ADMIN_TOUR_STATUSES].map((status) => ({
          to: pathWith({ status }),
          text: status ? ADMIN_TOUR_LABEL[status] : "All",
          current: status === filter.status,
        }))}
      />
      <AdminList
        query={useInfiniteQuery(toursQuery(filter))}
        what={["tour", "tours"]}
        narrowed={Boolean(filter.status ?? filter.provider)}
        all={listPath("tours")}
        none="Tours show up here once an approved provider creates one."
      >
        {(tour) => <AdminTourRow tour={tour} />}
      </AdminList>
    </DashboardShell>
  );
}

function OfProvider({ id, all }: { id: string; all: string }) {
  const { data } = useQuery(providerQuery(id));
  return <NarrowedTo to={all}>{`Tours of ${data?.business_name ?? "one provider"}`}</NarrowedTo>;
}
