import { infiniteQueryOptions, type QueryClient, queryOptions } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import { PROOF_REFRESH_MS, type Receipt } from "@/features/payouts/state";
import { stopLoading } from "@/lib/query";

const KEY = ["provider", "payouts"] as const;
const FRESH = { refetchOnWindowFocus: true } as const;

export const ownPayoutsQuery = infiniteQueryOptions({
  queryKey: [...KEY, "list"],
  queryFn: ({ pageParam, signal }) =>
    unwrap(
      api.GET("/api/v1/provider/payouts", {
        params: { query: { limit: 10, ...(pageParam ? { cursor: pageParam } : {}) } },
        signal,
      }),
    ),
  initialPageParam: null as string | null,
  getNextPageParam: (last) => last.page.next_cursor,
  ...FRESH,
});

const at = (id: string) => ({ params: { path: { payout_id: id } } });

export function ownPayoutQuery(id: string) {
  return queryOptions({
    queryKey: [...KEY, "one", id],
    queryFn: ({ signal }) =>
      unwrap(api.GET("/api/v1/provider/payouts/{payout_id}", { ...at(id), signal })),
    refetchInterval: PROOF_REFRESH_MS,
    ...FRESH,
  });
}

export function confirmPayout(id: string): Promise<Receipt> {
  return unwrap(api.POST("/api/v1/provider/payouts/{payout_id}/confirm", at(id)));
}

export function reportPayout(id: string, note: string): Promise<Receipt> {
  return unwrap(
    api.POST("/api/v1/provider/payouts/{payout_id}/report-problem", { ...at(id), body: { note } }),
  );
}

export function forgetPayouts(queryClient: QueryClient): void {
  void queryClient.invalidateQueries({ queryKey: KEY });
}

export function keepPayout(queryClient: QueryClient, receipt: Receipt): void {
  const { queryKey } = ownPayoutQuery(receipt.id);
  stopLoading(queryClient, queryKey);
  queryClient.setQueryData(queryKey, receipt);
  forgetPayouts(queryClient);
}
