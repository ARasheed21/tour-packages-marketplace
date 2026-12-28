import { useQuery } from "@tanstack/react-query";
import {
  Bell,
  CalendarCheck,
  CalendarX,
  ChartColumn,
  CreditCard,
  Image,
  KeyRound,
  Landmark,
  LayoutDashboard,
  Map,
  MapPin,
  ScrollText,
  SearchX,
  Settings,
  Shapes,
  ShieldBan,
  Star,
  Store,
  Tags,
  Users,
} from "lucide-react";
import { Outlet } from "react-router";

import { COUNT_AGAIN, type WorkGroup, WorkFrame } from "@/components/layout/WorkFrame";

import { paymentsToSolveQuery, providerCountQuery, tourCountQuery } from "./api";
import { ADMIN, listPath } from "./paths";
import { payoutsToSolveQuery } from "./payouts/api";

/** On phones these are in the bar, the others behind "More". */
const MAIN = [ADMIN, listPath("tours"), listPath("bookings"), listPath("payments")];

/** What waits for a decision, by list. A number that didn't load is left out. */
function useWaiting() {
  const refetchInterval = COUNT_AGAIN;
  return {
    providers: useQuery({ ...providerCountQuery("pending"), refetchInterval }).data,
    tours: useQuery({ ...tourCountQuery("pending_review"), refetchInterval }).data,
    payments: useQuery({ ...paymentsToSolveQuery, refetchInterval }).data,
    payouts: useQuery({ ...payoutsToSolveQuery, refetchInterval }).data,
  };
}

function menu(waiting: ReturnType<typeof useWaiting>): WorkGroup[] {
  return [
    { links: [{ to: ADMIN, label: "Dashboard", Icon: LayoutDashboard }] },
    {
      title: "Work",
      links: [
        {
          to: listPath("providers"),
          label: "Providers",
          Icon: Store,
          waiting: waiting.providers,
        },
        { to: listPath("tours"), label: "Tours", Icon: Map, waiting: waiting.tours },
        { to: listPath("bookings"), label: "Bookings", Icon: CalendarCheck },
        { to: listPath("reviews"), label: "Reviews", Icon: Star },
      ],
    },
    {
      title: "Money",
      links: [
        {
          to: listPath("payments"),
          label: "Payments",
          Icon: CreditCard,
          waiting: waiting.payments,
        },
        { to: listPath("payouts"), label: "Payouts", Icon: Landmark, waiting: waiting.payouts },
        { to: listPath("pricing"), label: "Pricing", Icon: Tags },
      ],
    },
    {
      title: "Catalog",
      links: [
        { to: listPath("categories"), label: "Categories", Icon: Shapes },
        { to: listPath("destinations"), label: "Destinations", Icon: MapPin },
        {
          to: listPath("cancellation-policies"),
          label: "Cancellation policies",
          Icon: CalendarX,
        },
        { to: listPath("media"), label: "Media", Icon: Image },
      ],
    },
    {
      title: "People",
      links: [
        { to: listPath("users"), label: "Users", Icon: Users },
        { to: listPath("notifications"), label: "Notifications", Icon: Bell },
      ],
    },
    {
      title: "System",
      links: [
        { to: listPath("analytics"), label: "Analytics", Icon: ChartColumn },
        { to: listPath("search"), label: "Search", Icon: SearchX },
        { to: listPath("settings"), label: "Settings", Icon: Settings },
        { to: listPath("blocks"), label: "Blocked addresses", Icon: ShieldBan },
        { to: listPath("api-keys"), label: "API keys", Icon: KeyRound },
        { to: listPath("audit-log"), label: "Audit log", Icon: ScrollText },
      ],
    },
  ];
}

export function AdminLayout() {
  return (
    <WorkFrame label="Admin" groups={menu(useWaiting())} main={MAIN}>
      <Outlet />
    </WorkFrame>
  );
}
