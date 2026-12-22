import type { Analytics, AnalyticsEvent } from "@/analytics/core";

/** Remembers what is counted instead of sending it. */
export function makeAnalytics(overrides: Partial<Analytics> = {}) {
  const events: AnalyticsEvent[] = [];
  const allowed: (boolean | null)[] = [];
  const analytics: Analytics = {
    track: (event) => void events.push(event),
    setAllowed: (value) => void allowed.push(value),
    flush: () => undefined,
    optedOut: () => false,
    setOptedOut: () => undefined,
    refusedByBrowser: () => false,
    ...overrides,
  };
  return {
    analytics,
    allowed,
    events,
    named: (name: string) => events.filter((event) => event.name === name),
    pages: () =>
      events.flatMap(({ name, props }) =>
        name === "page_opened" ? [(props as { page: string }).page] : [],
      ),
  };
}
