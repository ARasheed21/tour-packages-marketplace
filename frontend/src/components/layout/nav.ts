import {
  CalendarCheck,
  LayoutDashboard,
  type LucideIcon,
  ShieldCheck,
  UserRound,
} from "lucide-react";

import type { Role } from "@/auth/roles";

export interface NavItem {
  to: string;
  label: string;
  Icon: LucideIcon;
}

/** The account menu for each role. Later phases add their pages here. */
export function accountMenu(role: Role): NavItem[] {
  const profile = { to: "/account/profile", label: "My profile", Icon: UserRound };
  switch (role) {
    case "traveler":
      return [{ to: "/account/bookings", label: "My bookings", Icon: CalendarCheck }, profile];
    case "provider":
      return [{ to: "/provider", label: "Provider dashboard", Icon: LayoutDashboard }, profile];
    case "admin":
      return [{ to: "/admin", label: "Admin dashboard", Icon: ShieldCheck }, profile];
  }
}
