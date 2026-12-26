import { useQuery } from "@tanstack/react-query";
import {
  CalendarCheck,
  ChartColumn,
  Landmark,
  LayoutDashboard,
  Map,
  Store,
  Wallet,
} from "lucide-react";
import { useEffect } from "react";
import { Outlet } from "react-router";

import { useAuth } from "@/auth/AuthContext";
import { COUNT_AGAIN, type WorkGroup, WorkFrame } from "@/components/layout/WorkFrame";
import { PageSpinner } from "@/components/ui/spinner";
import { LoadError } from "@/components/ui/states";
import { DashboardShell } from "@/pages/DashboardShell";

import { bookingAgendaQuery, profileQuery } from "./api";
import { ApprovalNotice } from "./components/ApprovalNotice";
import {
  DASHBOARD,
  EARNINGS,
  INSIGHTS,
  ownPayoutsPath,
  ownToursPath,
  PROFILE,
  providerBookingsPath,
} from "./paths";
import { useProfile } from "./use-profile";

/** On phones these are in the bar, the others behind "More". */
const MAIN = [DASHBOARD, ownToursPath(), providerBookingsPath(), EARNINGS];

function menu(requests: number | undefined): WorkGroup[] {
  return [
    {
      links: [
        { to: DASHBOARD, label: "Dashboard", Icon: LayoutDashboard },
        { to: ownToursPath(), label: "Tours", Icon: Map },
        {
          to: providerBookingsPath(),
          label: "Bookings",
          Icon: CalendarCheck,
          waiting: requests,
        },
      ],
    },
    {
      title: "Money",
      links: [
        { to: EARNINGS, label: "Earnings", Icon: Wallet },
        { to: ownPayoutsPath(), label: "Payouts", Icon: Landmark },
      ],
    },
    {
      title: "Business",
      links: [
        { to: INSIGHTS, label: "Insights", Icon: ChartColumn },
        { to: PROFILE, label: "Business profile", Icon: Store },
      ],
    },
  ];
}

/** The frame of the provider's pages, and their business, which every page needs. */
export function ProviderLayout() {
  const profile = useQuery(profileQuery);
  const { user, setUser } = useAuth();

  // The sign-in answer also names the business, and can be a few minutes old.
  const { data } = profile;
  useEffect(() => {
    if (!data || !user?.provider) return;
    const { business_name, approval_status } = data;
    const known = user.provider;
    if (known.business_name === business_name && known.approval_status === approval_status) return;
    setUser({ ...user, provider: { ...known, business_name, approval_status } });
  }, [data, user, setUser]);

  // Businesses that were never approved have no bookings. Suspended ones can't answer.
  const requests = useQuery({
    ...bookingAgendaQuery("pending"),
    enabled: data?.approval_status === "approved",
    refetchInterval: COUNT_AGAIN,
  });

  return (
    <WorkFrame label="Provider" groups={menu(requests.data?.length)} main={MAIN}>
      {data ? (
        <Outlet context={data} />
      ) : profile.isError ? (
        <DashboardShell title="Provider area">
          <LoadError
            title="Your business didn't load"
            error={profile.error}
            retrying={profile.isFetching}
            onRetry={() => void profile.refetch()}
          />
        </DashboardShell>
      ) : (
        <PageSpinner label="Loading your business" />
      )}
    </WorkFrame>
  );
}

/**
 * Tours, bookings, earnings, payouts and insights, for providers who are or were approved. The others see where their
 * application stands. Suspended ones can still look at what they have.
 */
export function SellerPages() {
  const profile = useProfile();
  const waiting = profile.approval_status === "pending" || profile.approval_status === "rejected";
  if (waiting) {
    return (
      <DashboardShell title="Not open yet" description={profile.business_name}>
        <ApprovalNotice profile={profile} />
      </DashboardShell>
    );
  }
  return (
    <>
      {profile.approval_status === "suspended" ? (
        <div className="mx-auto max-w-page px-4 pt-6 sm:px-6 print:hidden">
          <ApprovalNotice profile={profile} />
        </div>
      ) : null}
      <Outlet context={profile} />
    </>
  );
}
