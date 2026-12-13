import { Fragment, type ReactNode } from "react";
import { Navigate, useLocation, useSearchParams } from "react-router";

import { PageSpinner } from "@/components/ui/spinner";

import { useAuth } from "./AuthContext";
import { homeFor, type Role, safeNext } from "./roles";

/** Marks the redirect that leaves the login and register pages. */
const FROM_SIGN_IN = { fromSignIn: true };

function cameFromSignIn(state: unknown): boolean {
  return typeof state === "object" && state !== null && "fromSignIn" in state;
}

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
  if (roles && !roles.includes(user.role)) {
    // Right after signing in, the remembered page may be one for another kind of account.
    const to = cameFromSignIn(location.state) ? homeFor(user.role) : "/forbidden";
    return <Navigate to={to} replace />;
  }
  // Another person signing in (in another tab) starts the page afresh, without what was typed.
  return <Fragment key={user.id}>{children}</Fragment>;
}

/**
 * Login and register pages send signed-in people on, instead of showing a form they don't need.
 * This is also how a successful login leaves the page: back to where the person was going.
 */
export function RedirectIfSignedIn({ children }: { children: ReactNode }) {
  const { status, user } = useAuth();
  const [params] = useSearchParams();
  if (status === "loading") return <PageSpinner label="Checking your session" />;
  if (user) {
    const to = safeNext(params.get("next")) ?? homeFor(user.role);
    return <Navigate to={to} state={FROM_SIGN_IN} replace />;
  }
  return children;
}
