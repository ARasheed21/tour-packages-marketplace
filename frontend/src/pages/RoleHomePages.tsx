import { CalendarCheck, Clock, ShieldCheck, XCircle } from "lucide-react";
import type { ReactNode } from "react";

import { useAuth } from "@/auth/AuthContext";
import type { User } from "@/auth/session";
import { Alert } from "@/components/ui/alert";
import { Card } from "@/components/ui/card";
import { useDocumentTitle } from "@/lib/use-document-title";

import { DashboardShell } from "./DashboardShell";

function EmptyState({
  icon,
  title,
  children,
}: {
  icon: ReactNode;
  title: string;
  children: ReactNode;
}) {
  return (
    <Card className="flex flex-col items-center px-6 py-12 text-center">
      <span className="grid size-12 place-items-center rounded-full bg-primary-soft text-primary [&_svg]:size-6">
        {icon}
      </span>
      <h2 className="mt-4 text-lg font-semibold">{title}</h2>
      <p className="mt-1 max-w-md text-sm text-muted-foreground">{children}</p>
    </Card>
  );
}

export function TravelerBookingsPage() {
  useDocumentTitle("My bookings");
  return (
    <DashboardShell title="My bookings" description="Your booking requests and trips.">
      <EmptyState icon={<CalendarCheck aria-hidden />} title="No bookings yet">
        Booking tours arrives in the next releases. Your requests will be listed here.
      </EmptyState>
    </DashboardShell>
  );
}

type Approval = NonNullable<User["provider"]>["approval_status"];

const APPROVAL: Record<
  Approval,
  { tone: "info" | "success" | "danger"; title: string; text: string }
> = {
  pending: {
    tone: "info",
    title: "Waiting for approval",
    text: "Our team is reviewing your business. You can list tours as soon as it is approved.",
  },
  approved: {
    tone: "success",
    title: "Approved",
    text: "Your business is approved. Tour tools arrive in the next releases.",
  },
  rejected: {
    tone: "danger",
    title: "Not approved",
    text: "Your business was not approved. Update your business profile and contact us to try again.",
  },
  suspended: {
    tone: "danger",
    title: "Suspended",
    text: "Your business is suspended, so your tours are hidden. Contact us to resolve it.",
  },
};

const APPROVAL_ICON: Record<Approval, ReactNode> = {
  pending: <Clock aria-hidden />,
  approved: <ShieldCheck aria-hidden />,
  rejected: <XCircle aria-hidden />,
  suspended: <XCircle aria-hidden />,
};

export function ProviderHomePage() {
  useDocumentTitle("Provider dashboard");
  const { user } = useAuth();
  const provider = user?.provider;
  return (
    <DashboardShell title="Provider dashboard" description={provider?.business_name}>
      {provider ? (
        <Alert tone={APPROVAL[provider.approval_status].tone}>
          <p className="font-semibold">
            <span className="sr-only">Approval status: </span>
            {APPROVAL[provider.approval_status].title}
          </p>
          <p>{APPROVAL[provider.approval_status].text}</p>
        </Alert>
      ) : null}
      <div className="mt-6">
        <EmptyState
          icon={provider ? APPROVAL_ICON[provider.approval_status] : <ShieldCheck aria-hidden />}
          title="Your tours will appear here"
        >
          Creating tours, adding dates and photos, and answering booking requests come in a later
          release.
        </EmptyState>
      </div>
    </DashboardShell>
  );
}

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
