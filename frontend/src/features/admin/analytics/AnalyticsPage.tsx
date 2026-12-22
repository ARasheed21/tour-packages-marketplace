import { FilterLinks } from "@/components/ui/filter-links";
import { Insights } from "@/features/insights/Insights";
import { PeriodLinks } from "@/features/insights/parts";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { onePath } from "../paths";
import { useFilters } from "../use-filters";
import { Demand } from "./Demand";
import { Health } from "./Health";
import { Traffic } from "./Traffic";

const TABS = [
  [null, "Overview"],
  ["traffic", "Traffic"],
  ["demand", "Demand"],
  ["health", "Is counting working?"],
] as const;

export function AnalyticsPage() {
  useDocumentTitle("Analytics");
  const { oneOf, pathWith } = useFilters();
  const tab = oneOf("tab", ["traffic", "demand", "health"]);
  return (
    <DashboardShell
      title="Analytics"
      description="Visits, requests and what people look for, for the whole website. Providers' and admins' own visits are not counted."
    >
      <FilterLinks
        label="Reports"
        links={TABS.map(([name, text]) => ({
          to: pathWith({ tab: name }),
          text,
          current: name === tab,
        }))}
      />
      {tab === null ? (
        <Insights
          area="admin"
          tourPath={(id) => onePath("tours", id)}
          nothing="Visits show up here within a few minutes. If there should be some, look at “Is counting working?”."
        />
      ) : (
        <>
          <PeriodLinks />
          {tab === "traffic" ? <Traffic /> : null}
          {tab === "demand" ? <Demand /> : null}
          {tab === "health" ? <Health /> : null}
        </>
      )}
    </DashboardShell>
  );
}
