import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { NavLink, Outlet } from "react-router";

import { useAuth } from "@/auth/AuthContext";
import { PageSpinner } from "@/components/ui/spinner";
import { LoadError } from "@/components/ui/states";
import { DashboardShell } from "@/pages/DashboardShell";

import { profileQuery } from "./api";
import { ApprovalNotice } from "./components/ApprovalNotice";
import { DASHBOARD, ownToursPath, PROFILE, providerBookingsPath } from "./paths";
import { useProfile } from "./use-profile";

const LINKS = [
  { to: DASHBOARD, label: "Dashboard" },
  { to: ownToursPath(), label: "Tours" },
  { to: providerBookingsPath(), label: "Bookings" },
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
      <nav aria-label="Provider" className="border-b border-border-strong bg-surface">
        <ul className="mx-auto flex max-w-page gap-5 overflow-x-auto px-4 sm:gap-8 sm:px-6">
          {LINKS.map(({ to, label }) => (
            <li key={to} className="shrink-0">
              <NavLink
                to={to}
                end={to === DASHBOARD}
                className="relative flex h-12 items-center text-sm font-medium text-muted-foreground transition-colors after:absolute after:inset-x-0 after:bottom-0 after:h-0.5 hover:text-primary focus-visible:outline-2 focus-visible:-outline-offset-2 aria-[current=page]:font-semibold aria-[current=page]:text-primary aria-[current=page]:after:bg-primary"
              >
                {label}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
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
 * Tours and bookings, for providers who are or were approved. The others see where their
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
        <div className="mx-auto max-w-page px-4 pt-6 sm:px-6">
          <ApprovalNotice profile={profile} />
        </div>
      ) : null}
      <Outlet context={profile} />
    </>
  );
}
