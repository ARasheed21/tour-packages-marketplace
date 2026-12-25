import { Outlet } from "react-router";

import { AreaNav } from "@/components/layout/AreaNav";

import { ADMIN, listPath } from "./paths";

const LINKS = [
  { to: ADMIN, label: "Dashboard" },
  { to: listPath("providers"), label: "Providers" },
  { to: listPath("tours"), label: "Tours" },
  { to: listPath("bookings"), label: "Bookings" },
  { to: listPath("payments"), label: "Payments" },
  { to: listPath("payouts"), label: "Payouts" },
  { to: listPath("reviews"), label: "Reviews" },
  { to: listPath("users"), label: "Users" },
  { to: listPath("categories"), label: "Categories" },
  { to: listPath("destinations"), label: "Destinations" },
  { to: listPath("cancellation-policies"), label: "Cancellation policies" },
  { to: listPath("notifications"), label: "Notifications" },
  { to: listPath("media"), label: "Media" },
  { to: listPath("analytics"), label: "Analytics" },
  { to: listPath("pricing"), label: "Pricing" },
  { to: listPath("settings"), label: "Settings" },
  { to: listPath("blocks"), label: "Blocked addresses" },
  { to: listPath("api-keys"), label: "API keys" },
  { to: listPath("audit-log"), label: "Audit log" },
];

export function AdminLayout() {
  return (
    <>
      <AreaNav label="Admin" links={LINKS} />
      <Outlet />
    </>
  );
}
