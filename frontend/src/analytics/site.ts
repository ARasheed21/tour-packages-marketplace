import { createAnalytics } from "./core";

/** The one of this website. With plain `fetch`, not the API client, which adds the access token. */
export const siteAnalytics = createAnalytics({ endpoint: "/api/v1/analytics/events" });
