import {
  Bell,
  CalendarCheck,
  LayoutDashboard,
  type LucideIcon,
  Map,
  ShieldCheck,
  Store,
  UserRound,
} from "lucide-react";

import type { Role } from "@/auth/roles";

export interface NavItem {
  to: string;
  label: string;
  Icon: LucideIcon;
}

/** The account menu for each role. An area shows its other pages in a strip of its own. */
export function accountMenu(role: Role): NavItem[] {
  const profile = { to: "/account/profile", label: "My profile", Icon: UserRound };
  const inbox = { to: "/notifications", label: "Notifications", Icon: Bell };
  switch (role) {
    case "traveler":
      return [
        { to: "/account/bookings", label: "My bookings", Icon: CalendarCheck },
        inbox,
        profile,
      ];
    case "provider":
      return [
        { to: "/provider", label: "Provider dashboard", Icon: LayoutDashboard },
        { to: "/provider/tours", label: "My tours", Icon: Map },
        { to: "/provider/bookings", label: "Bookings", Icon: CalendarCheck },
        { to: "/provider/profile", label: "Business profile", Icon: Store },
        inbox,
        profile,
      ];
    case "admin":
      return [
        { to: "/admin", label: "Admin dashboard", Icon: ShieldCheck },
        { to: "/admin/providers", label: "Providers", Icon: Store },
        { to: "/admin/tours", label: "Manage tours", Icon: Map },
        { to: "/admin/bookings", label: "Bookings", Icon: CalendarCheck },
        inbox,
        profile,
      ];
  }
}
