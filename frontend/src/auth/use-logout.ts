import { useEffect } from "react";
import { useLocation, useNavigate } from "react-router";

import { logout } from "./api";

const LOG_OUT = { logOut: true };

function asksToLogOut(state: unknown): boolean {
  return typeof state === "object" && state !== null && "logOut" in state;
}

/**
 * Leaves for the home page, which then logs out (see useLogoutOnArrival). In this order, because
 * a protected page would otherwise send the signed-out person to log in, and remember itself for
 * whoever logs in next. A page with unsaved changes can ask first: staying there also stays
 * signed in, and leaving it logs out.
 */
export function useLogout(): () => void {
  const navigate = useNavigate();
  return () => void navigate("/", { replace: true, state: LOG_OUT });
}

/** The second half of logging out. For the layout around all pages. */
export function useLogoutOnArrival(): void {
  const { state } = useLocation() as { state: unknown };
  const navigate = useNavigate();
  useEffect(() => {
    if (!asksToLogOut(state)) return;
    // So coming back to this page later doesn't log out again.
    void navigate("/", { replace: true, state: null });
    void logout().catch(() => undefined);
  }, [state, navigate]);
}
