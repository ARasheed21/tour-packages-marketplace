import { type ReactNode, useEffect } from "react";

import { useAuth } from "@/auth/AuthContext";

import { AnalyticsContext } from "./AnalyticsContext";
import type { Analytics } from "./core";

/**
 * Counts visitors and travelers. Providers and admins look at their own tours all day, which would
 * spoil the numbers. The API is never told who somebody is: this decides here, in the browser.
 */
export function AnalyticsProvider({
  analytics,
  children,
}: {
  analytics: Analytics;
  children: ReactNode;
}) {
  const { status, user } = useAuth();
  const allowed = status === "loading" ? null : !user || user.role === "traveler";
  useEffect(() => analytics.setAllowed(allowed), [analytics, allowed]);
  return <AnalyticsContext.Provider value={analytics}>{children}</AnalyticsContext.Provider>;
}
