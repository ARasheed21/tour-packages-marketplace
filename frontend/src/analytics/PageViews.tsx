import { useLayoutEffect, useRef } from "react";
import { NavigationType, useLocation, useNavigationType } from "react-router";

import type { SAME_PAGE } from "@/lib/same-page";
import { PAGE_NAMED } from "@/lib/use-document-title";

import { useTrack } from "./AnalyticsContext";
import { pageAt } from "./pages";

/**
 * Counts each page once it names itself, which is when a person sees it. So an address that only
 * sends people on to the login page, or that is still loading, is not a page. Place it before the
 * pages: it has to listen before the first one names itself.
 */
export function PageViews() {
  const track = useTrack();
  const location = useLocation();
  const { pathname } = location;
  const state = location.state as Partial<typeof SAME_PAGE> | null;
  const corrected = useNavigationType() === NavigationType.Replace && state?.samePage === true;
  const current = useRef(pathname);
  const counted = useRef<string | null>(null);

  // Layout effects all run before the effects in which pages name themselves.
  useLayoutEffect(() => {
    if (corrected && counted.current === current.current) counted.current = pathname;
    current.current = pathname;
  }, [pathname, corrected]);

  useLayoutEffect(() => {
    const onNamed = () => {
      if (counted.current === current.current) return;
      counted.current = current.current;
      track({ name: "page_opened", props: { page: pageAt(current.current) } });
    };
    document.addEventListener(PAGE_NAMED, onNamed);
    return () => document.removeEventListener(PAGE_NAMED, onNamed);
  }, [track]);

  return null;
}
