import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router";

import { SITE_NAME } from "@/lib/use-document-title";

/**
 * A browser that loads a new page starts the keyboard at its top, and a screen reader says the
 * page's name. This app changes pages without loading one, so it has to do both itself.
 */
export function PageChange() {
  const { pathname } = useLocation();
  const focusedPath = useRef(pathname);
  const announcedPath = useRef(pathname);
  const currentPath = useRef(pathname);
  const [name, setName] = useState("");

  useEffect(() => {
    currentPath.current = pathname;
    if (focusedPath.current === pathname) return;
    focusedPath.current = pathname;
    // After a closing menu has given the focus back to its button.
    const timer = setTimeout(() => {
      const main = document.getElementById("main");
      const active = document.activeElement;
      // The page has put the focus somewhere itself, or a window is open over it.
      if (main?.contains(active) || active?.closest("[role=dialog], [role=alertdialog]")) return;
      main?.focus({ preventScroll: true });
    });
    return () => clearTimeout(timer);
  }, [pathname]);

  // Some pages know their name only once their data is there. All of them put it in the title.
  useEffect(() => {
    const observer = new MutationObserver(() => {
      if (announcedPath.current === currentPath.current) return;
      announcedPath.current = currentPath.current;
      setName(document.title.replace(` | ${SITE_NAME}`, ""));
    });
    observer.observe(document.head, { childList: true, subtree: true, characterData: true });
    return () => observer.disconnect();
  }, []);

  return (
    <div data-page-announcer aria-live="polite" className="sr-only">
      {name}
    </div>
  );
}
