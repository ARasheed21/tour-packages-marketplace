import { useEffect, useRef, useState } from "react";
import { NavigationType, useLocation, useNavigationType } from "react-router";

import type { SAME_PAGE } from "@/lib/same-page";
import { PAGE_NAMED } from "@/lib/use-document-title";

/**
 * A browser that loads a new page starts the keyboard at its top, and a screen reader says the
 * page's name. This app changes pages without loading one, so it has to do both itself.
 */
export function PageChange() {
  const location = useLocation();
  const { pathname } = location;
  const state = location.state as Partial<typeof SAME_PAGE> | null;
  // The state stays with the address, so coming back to it later is a change of page again.
  const corrected = useNavigationType() === NavigationType.Replace && state?.samePage === true;
  const focusedPath = useRef(pathname);
  const announcedPath = useRef(pathname);
  const currentPath = useRef(pathname);
  const [page, setPage] = useState({ path: "", name: "" });

  useEffect(() => {
    if (corrected) {
      if (announcedPath.current === currentPath.current) announcedPath.current = pathname;
      focusedPath.current = pathname;
    }
    currentPath.current = pathname;
    if (focusedPath.current === pathname) return;
    focusedPath.current = pathname;
    // After a closing menu has given the focus back to its button.
    setTimeout(() => {
      const main = document.getElementById("main");
      const active = document.activeElement;
      // A window is open, or the page has put the focus somewhere itself. The menu of an area is
      // in the page too, but there the focus is only left over from the click.
      if (active?.closest("[role=dialog], [role=alertdialog]")) return;
      if (main?.contains(active) && !active?.closest("nav")) return;
      main?.focus({ preventScroll: true });
    });
  }, [pathname, corrected]);

  // Some pages know their name only once their data is there.
  useEffect(() => {
    const onNamed = (event: Event) => {
      const name = (event as CustomEvent<string>).detail;
      // The page's effects run before the one above, which notes the new address.
      queueMicrotask(() => {
        const path = currentPath.current;
        if (announcedPath.current === path) return;
        announcedPath.current = path;
        setPage({ path, name });
      });
    };
    document.addEventListener(PAGE_NAMED, onNamed);
    return () => document.removeEventListener(PAGE_NAMED, onNamed);
  }, []);

  return (
    <div data-page-announcer aria-live="polite" className="sr-only">
      {/* A new element each time, or a page with the same name as the last would go unsaid. */}
      {page.name ? <span key={page.path}>{page.name}</span> : null}
    </div>
  );
}
