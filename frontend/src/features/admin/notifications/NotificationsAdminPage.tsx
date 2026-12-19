import { FilterLinks } from "@/components/ui/filter-links";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { listPath } from "../paths";
import { useFilters } from "../use-filters";
import { AnnouncementForm } from "./AnnouncementForm";
import { DeadEvents } from "./DeadEvents";
import { Deliveries } from "./Deliveries";

const TABS = [
  [null, "Deliveries"],
  ["events", "Dead events"],
  ["announcement", "Announcement"],
] as const;

export function NotificationsAdminPage() {
  useDocumentTitle("Notifications");
  const tab = useFilters().oneOf("tab", ["events", "announcement"]);
  return (
    <DashboardShell
      title="Notifications"
      description="What people were told, what got stuck on the way, and a message to everyone."
    >
      <FilterLinks
        label="Parts of this page"
        links={TABS.map(([name, text]) => ({
          to: listPath("notifications", name ? { tab: name } : {}),
          text,
          current: name === tab,
        }))}
      />
      {tab === null ? <Deliveries /> : null}
      {tab === "events" ? <DeadEvents /> : null}
      {/* Always there, so that a draft survives a look at another tab. */}
      <div hidden={tab !== "announcement"}>
        <AnnouncementForm />
      </div>
    </DashboardShell>
  );
}
