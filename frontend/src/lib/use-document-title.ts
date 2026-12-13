import { useEffect } from "react";

export const SITE_NAME = "Tour Packages";

/** Sent whenever a page names itself, also when the name is the same as before. */
export const PAGE_NAMED = "page-named";

/** Names the browser tab after the page, which also tells screen reader users where they are. */
export function useDocumentTitle(title: string | null): void {
  useEffect(() => {
    document.title = title ? `${title} | ${SITE_NAME}` : SITE_NAME;
    document.dispatchEvent(new CustomEvent(PAGE_NAMED, { detail: title ?? SITE_NAME }));
  }, [title]);
}
