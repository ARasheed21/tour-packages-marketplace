import { useOutletContext } from "react-router";

import type { Profile } from "./api";

/** The signed-in provider's business. Only inside ProviderLayout, which loads it first. */
export function useProfile(): Profile {
  return useOutletContext<Profile>();
}

/** The API takes changes to tours, dates and bookings from approved providers only. */
export function useCanSell(): boolean {
  return useProfile().approval_status === "approved";
}
