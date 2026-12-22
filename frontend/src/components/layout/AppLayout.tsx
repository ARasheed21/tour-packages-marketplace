import { type Location, Outlet, ScrollRestoration } from "react-router";

import { PageViews } from "@/analytics/PageViews";
import { useLogoutOnArrival } from "@/auth/use-logout";

import { PageChange } from "./PageChange";
import { SiteFooter } from "./SiteFooter";
import { SiteHeader } from "./SiteHeader";

/**
 * What a scroll position is remembered under. The first page of every visit has the key "default",
 * so without the address another page opened in the same tab would start scrolled down.
 */
function scrollKey({ key, pathname, search }: Location): string {
  return key === "default" ? pathname + search : key;
}

export function AppLayout() {
  useLogoutOnArrival();
  return (
    <div className="flex min-h-dvh flex-col">
      <PageViews />
      <a
        href="#main"
        className="sr-only z-50 rounded-button bg-primary px-4 py-2 text-white focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
      >
        Skip to content
      </a>
      <SiteHeader />
      <main id="main" tabIndex={-1} className="flex-1 focus:outline-none">
        <Outlet />
      </main>
      <SiteFooter />
      <PageChange />
      <ScrollRestoration getKey={scrollKey} />
    </div>
  );
}
