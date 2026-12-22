import { createContext, useCallback, useContext, useEffect, useRef } from "react";

import type { Analytics } from "./core";
import type { WebEvent } from "./events";

/** Without a provider, as in most tests, nothing is counted. */
const NOBODY_COUNTS: Analytics = {
  track: () => undefined,
  setAllowed: () => undefined,
  flush: () => undefined,
  optedOut: () => false,
  setOptedOut: () => undefined,
  refusedByBrowser: () => false,
};

export const AnalyticsContext = createContext<Analytics>(NOBODY_COUNTS);

export function useAnalytics(): Analytics {
  return useContext(AnalyticsContext);
}

export type Track = (event: WebEvent) => void;

export function useTrack(): Track {
  const analytics = useAnalytics();
  return useCallback((event) => analytics.track(event), [analytics]);
}

/**
 * Counts something that is on screen: once for each key while the component is there, however often
 * it draws itself or loads its data again. `null`: it isn't there yet.
 */
export function useSeen(key: string | null, event: () => WebEvent): void {
  const track = useTrack();
  const counted = useRef(new Set<string>());
  useEffect(() => {
    if (key === null || counted.current.has(key)) return;
    counted.current.add(key);
    track(event());
  });
}
