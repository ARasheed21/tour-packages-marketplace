import { useInfiniteQuery } from "@tanstack/react-query";

import { FilterLinks } from "@/components/ui/filter-links";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { providersQuery } from "../api";
import { AdminList } from "../components/AdminList";
import { FilterBar, SearchBox } from "../components/Filters";
import { listPath } from "../paths";
import { useFilters } from "../use-filters";
import { ProviderRow } from "./ProviderRow";
import { APPROVAL_LABEL, APPROVAL_STATUSES } from "./status";

export function ProvidersPage() {
  useDocumentTitle("Providers");
  const { pathWith, oneOf, text } = useFilters();
  const filter = { status: oneOf("status", APPROVAL_STATUSES), q: text("q") };
  return (
    <DashboardShell title="Providers" description="The businesses that offer tours, newest first.">
      <FilterBar>
        <SearchBox label="Search providers" placeholder="Business, name or email" />
      </FilterBar>
      <FilterLinks
        label="Filter providers"
        links={[null, ...APPROVAL_STATUSES].map((status) => ({
          to: pathWith({ status }),
          text: status ? APPROVAL_LABEL[status] : "All",
          current: status === filter.status,
        }))}
      />
      <AdminList
        query={useInfiniteQuery(providersQuery(filter))}
        what={["provider", "providers"]}
        narrowed={Boolean(filter.status ?? filter.q)}
        all={listPath("providers")}
        none="Businesses that register as a provider show up here for approval."
      >
        {(provider) => <ProviderRow provider={provider} />}
      </AdminList>
    </DashboardShell>
  );
}
