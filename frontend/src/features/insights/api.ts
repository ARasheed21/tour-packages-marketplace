import { keepPreviousData, queryOptions } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema";

type Schemas = components["schemas"];
export type Overview = Schemas["OverviewOut"];
export type TourReport = Schemas["SubjectsOut"];
export type TourRow = Schemas["SubjectRow"];
export type Funnel = Schemas["FunnelOut"];
export type FunnelStep = Schemas["StepOut"];
export type Traffic = Schemas["TrafficOut"];
export type Demand = Schemas["DemandOut"];

/** Providers see their own tours, admins everything. The API decides that by who asks. */
export type Area = "provider" | "admin";

export const PERIODS = ["7", "30", "90"] as const;
export const DEFAULT_PERIOD = "30";

const DAY = 24 * 60 * 60 * 1000;

/** The last so many UTC days, today included. */
export function lastDays(count: number, now = new Date()): { from: string; to: string } {
  const day = (ago: number) => new Date(now.getTime() - ago * DAY).toISOString().slice(0, 10);
  return { from: day(count - 1), to: day(0) };
}

const REPORT = {
  // While another period loads, the page keeps the old numbers, dimmed.
  placeholderData: keepPreviousData,
  staleTime: 60_000,
} as const;

export function overviewQuery(area: Area, days: number) {
  // Thirteen weeks are easier to read than ninety days.
  const query = { ...lastDays(days), by: days > 31 ? ("week" as const) : ("day" as const) };
  return queryOptions({
    queryKey: [area, "analytics", "overview", query],
    queryFn: ({ signal }) =>
      unwrap(api.GET(`/api/v1/${area}/analytics/overview`, { params: { query }, signal })),
    ...REPORT,
  });
}

export function tourReportQuery(area: Area, days: number) {
  const query = lastDays(days);
  return queryOptions({
    queryKey: [area, "analytics", "tours", query],
    queryFn: ({ signal }) =>
      unwrap(api.GET(`/api/v1/${area}/analytics/tours`, { params: { query }, signal })),
    ...REPORT,
  });
}

export function funnelQuery(area: Area, days: number, tour: string | null) {
  const query = { ...lastDays(days), subject_id: tour };
  return queryOptions({
    queryKey: [area, "analytics", "funnel", query],
    queryFn: ({ signal }) =>
      unwrap(api.GET(`/api/v1/${area}/analytics/funnel`, { params: { query }, signal })),
    ...REPORT,
  });
}

export function trafficQuery(days: number) {
  const query = lastDays(days);
  return queryOptions({
    queryKey: ["admin", "analytics", "traffic", query],
    queryFn: ({ signal }) =>
      unwrap(api.GET("/api/v1/admin/analytics/traffic", { params: { query }, signal })),
    ...REPORT,
  });
}

export function demandQuery(days: number) {
  const query = lastDays(days);
  return queryOptions({
    queryKey: ["admin", "analytics", "demand", query],
    queryFn: ({ signal }) =>
      unwrap(api.GET("/api/v1/admin/analytics/demand", { params: { query }, signal })),
    ...REPORT,
  });
}
