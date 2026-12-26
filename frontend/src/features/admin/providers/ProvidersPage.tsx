import { useInfiniteQuery } from "@tanstack/react-query";

import { FilterTabs } from "@/components/ui/filter-tabs";
import { ListPanel } from "@/components/ui/list-panel";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { providersQuery } from "../api";
import { AdminList } from "../components/AdminList";
import { FilterBar, SearchBox } from "../components/Filters";
import { listPath } from "../paths";
import { useFilters } from "../use-filters";
import { PROVIDER_COLUMNS } from "../columns";
import { ProviderRow } from "./ProviderRow";
import { APPROVAL_LABEL, APPROVAL_STATUSES } from "./status";

export function ProvidersPage() {
  useDocumentTitle("Providers");
  const { pathWith, oneOf, text } = useFilters();
  const filter = { status: oneOf("status", APPROVAL_STATUSES), q: text("q") };
  return (
    <DashboardShell title="Providers" description="The businesses that offer tours, newest first.">
      <ListPanel>
        {" "}
        <FilterTabs
          label="Filter providers"
          links={[null, ...APPROVAL_STATUSES].map((status) => ({
            to: pathWith({ status }),
            text: status ? APPROVAL_LABEL[status] : "All",
            current: status === filter.status,
          }))}
        />
        <FilterBar>
          <SearchBox label="Search providers" placeholder="Business, name or email" />
        </FilterBar>
        <AdminList
          columns={PROVIDER_COLUMNS}
          query={useInfiniteQuery(providersQuery(filter))}
          what={["provider", "providers"]}
          narrowed={Boolean(filter.status ?? filter.q)}
          all={listPath("providers")}
          none="Businesses that register as a provider show up here for approval."
        >
          {(provider) => <ProviderRow provider={provider} columns={PROVIDER_COLUMNS} />}
        </AdminList>
      </ListPanel>
    </DashboardShell>
  );
}
