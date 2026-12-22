import { Link } from "react-router";

import { Insights } from "@/features/insights/Insights";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { ownToursPath, ownTourPath } from "../paths";

export function InsightsPage() {
  useDocumentTitle("Insights");
  return (
    <DashboardShell
      title="Insights"
      description="How many people look at your tours, and how many ask to book. Your own visits are not counted."
    >
      <Insights
        area="provider"
        tourPath={ownTourPath}
        nothing={
          <>
            Once travelers look at your published tours, you see here how many there were and how
            far they got. Check that{" "}
            <Link to={ownToursPath()} className="font-semibold text-primary underline">
              your tours
            </Link>{" "}
            are live and have dates.
          </>
        }
      />
    </DashboardShell>
  );
}
