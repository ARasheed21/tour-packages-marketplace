import { useSyncExternalStore } from "react";

/** A few pixels, so that a phone's bounce at the top doesn't count as scrolling. */
const TOP_PX = 8;

function subscribe(onChange: () => void): () => void {
  window.addEventListener("scroll", onChange, { passive: true });
  return () => window.removeEventListener("scroll", onChange);
}

/** Whether the page is scrolled to its top. */
export function useAtTop(): boolean {
  return useSyncExternalStore(subscribe, () => window.scrollY <= TOP_PX);
}
