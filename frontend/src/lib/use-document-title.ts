import { useEffect } from "react";

export const SITE_NAME = "Tour Packages";

/** Names the browser tab after the page, which also tells screen reader users where they are. */
export function useDocumentTitle(title: string | null): void {
  useEffect(() => {
    document.title = title ? `${title} | ${SITE_NAME}` : SITE_NAME;
  }, [title]);
}
