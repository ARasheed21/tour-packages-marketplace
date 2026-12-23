import { queryOptions } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema";
import { PROOF_REFRESH_MS, type PayoutStatus } from "@/features/payouts/state";

import { countQuery, FRESH, listQuery, type LoadPage, oneQuery } from "../api";

type Schemas = components["schemas"];
export type AdminPayout = Schemas["AdminPayoutOut"];
export type ReadyPayee = Schemas["ReadyPayeeOut"];
export type ReadyLine = Schemas["ReadyLineOut"];
export type ReadyLines = Schemas["ReadyLinesOut"];
export type IssueInput = Schemas["PayoutIssue"];
export type Settlement = Schemas["SettlementOut"];

export type PayoutShow = PayoutStatus | "attention" | "all";

export const readyPayeesQuery = queryOptions({
  queryKey: ["admin", "payouts", "ready"],
  queryFn: ({ signal }) => unwrap(api.GET("/api/v1/admin/payouts/ready", { signal })),
  ...FRESH,
});

export function readyLinesQuery(providerId: string) {
  return queryOptions({
    queryKey: ["admin", "payouts", "ready", providerId],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/admin/payouts/ready/{provider_id}", {
          params: { path: { provider_id: providerId } },
          signal,
        }),
      ),
    ...FRESH,
  });
}

function loadPayouts(show: PayoutShow): LoadPage<Schemas["PayoutRow"]> {
  const filter =
    show === "all" ? {} : show === "attention" ? { needs_attention: true } : { status: show };
  return (page, signal) =>
    unwrap(api.GET("/api/v1/admin/payouts", { params: { query: { ...filter, ...page } }, signal }));
}

export function payoutsQuery(show: PayoutShow) {
  return listQuery("payouts", { show }, loadPayouts(show));
}

export const payoutsToSolveQuery = countQuery(
  "payouts",
  { show: "attention" },
  loadPayouts("attention"),
);

export function payoutQuery(id: string) {
  return {
    ...oneQuery("payouts", id, (signal) =>
      unwrap(
        api.GET("/api/v1/admin/payouts/{payout_id}", {
          params: { path: { payout_id: id } },
          signal,
        }),
      ),
    ),
    refetchInterval: PROOF_REFRESH_MS,
  };
}

/** Only the bookings that were on screen, so nobody pays out something they haven't seen. */
export function preparePayout(providerId: string, earningIds: string[]): Promise<AdminPayout> {
  return unwrap(
    api.POST("/api/v1/admin/payouts", {
      body: { provider_id: providerId, earning_ids: earningIds },
    }),
  );
}

const at = (id: string) => ({ params: { path: { payout_id: id } } });

export function refreshPayout(id: string): Promise<AdminPayout> {
  return unwrap(api.POST("/api/v1/admin/payouts/{payout_id}/refresh", at(id)));
}

export function askSettlement(id: string): Promise<Settlement> {
  return unwrap(api.POST("/api/v1/admin/payouts/{payout_id}/settlement", at(id)));
}

export function issuePayout(id: string, body: IssueInput): Promise<AdminPayout> {
  return unwrap(api.POST("/api/v1/admin/payouts/{payout_id}/issue", { ...at(id), body }));
}

export function cancelPayout(id: string, reason: string | null): Promise<AdminPayout> {
  return unwrap(
    api.POST("/api/v1/admin/payouts/{payout_id}/cancel", { ...at(id), body: { reason } }),
  );
}

export function solvePayout(id: string, note: string): Promise<AdminPayout> {
  return unwrap(api.POST("/api/v1/admin/payouts/{payout_id}/solve", { ...at(id), body: { note } }));
}
