import { ShieldCheck } from "lucide-react";

import { EmptyState } from "@/components/ui/states";
import { useDocumentTitle } from "@/lib/use-document-title";

import { DashboardShell } from "./DashboardShell";

export function AdminHomePage() {
  useDocumentTitle("Admin dashboard");
  return (
    <DashboardShell
      title="Admin dashboard"
      description="Moderate users, providers, tours and bookings."
    >
      <EmptyState icon={<ShieldCheck aria-hidden />} title="Admin tools are on the way">
        Approving providers and tours, managing bookings and the audit log arrive in a later
        release.
      </EmptyState>
    </DashboardShell>
  );
}
