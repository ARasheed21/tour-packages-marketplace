import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { Outlet } from "react-router";

import { useAuth } from "@/auth/AuthContext";
import { AreaNav } from "@/components/layout/AreaNav";
import { PageSpinner } from "@/components/ui/spinner";
import { LoadError } from "@/components/ui/states";
import { DashboardShell } from "@/pages/DashboardShell";

import { profileQuery } from "./api";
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

const LINKS = [
  { to: DASHBOARD, label: "Dashboard" },
  { to: ownToursPath(), label: "Tours" },
  { to: providerBookingsPath(), label: "Bookings" },
  { to: EARNINGS, label: "Earnings" },
  { to: ownPayoutsPath(), label: "Payouts" },
  { to: INSIGHTS, label: "Insights" },
  { to: PROFILE, label: "Business profile" },
];

/** The menu of the provider's pages, and their business, which every page needs. */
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

  return (
    <>
      <AreaNav label="Provider" links={LINKS} />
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
    </>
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
