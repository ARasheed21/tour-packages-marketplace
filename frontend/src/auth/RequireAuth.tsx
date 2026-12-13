import type { ReactNode } from "react";
import { Navigate, useLocation, useSearchParams } from "react-router";

import { PageSpinner } from "@/components/ui/spinner";

import { useAuth } from "./AuthContext";
import { homeFor, type Role, safeNext } from "./roles";

/**
 * Hides pages a visitor can't use. This is for convenience only: the API is the real guard and
 * refuses the data anyway.
 */
export function RequireAuth({ roles, children }: { roles?: Role[]; children: ReactNode }) {
  const { status, user } = useAuth();
  const location = useLocation();

  if (status === "loading") return <PageSpinner label="Checking your session" />;
  if (!user) {
    const next = `${location.pathname}${location.search}`;
    return <Navigate to={`/login?next=${encodeURIComponent(next)}`} replace />;
  }
  if (roles && !roles.includes(user.role)) return <Navigate to="/forbidden" replace />;
  return children;
}

/**
 * Login and register pages send signed-in people on, instead of showing a form they don't need.
 * This is also how a successful login leaves the page: back to where the person was going.
 */
export function RedirectIfSignedIn({ children }: { children: ReactNode }) {
  const { status, user } = useAuth();
  const [params] = useSearchParams();
  if (status === "loading") return <PageSpinner label="Checking your session" />;
  if (user) return <Navigate to={safeNext(params.get("next")) ?? homeFor(user.role)} replace />;
  return children;
}
