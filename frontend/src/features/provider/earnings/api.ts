import { infiniteQueryOptions, queryOptions } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { BankAccountInput, EarningState } from "@/features/earnings/state";

const PER_PAGE = 10;
/** Time alone makes money ready, and our team can hold it. */
const FRESH = { refetchOnWindowFocus: true } as const;

export const EARNINGS_KEY = ["provider", "earnings"] as const;

export const balanceQuery = queryOptions({
  queryKey: [...EARNINGS_KEY, "balance"],
  queryFn: ({ signal }) => unwrap(api.GET("/api/v1/provider/balance", { signal })),
  ...FRESH,
});

export function earningsQuery(state: EarningState | null) {
  return infiniteQueryOptions({
    queryKey: [...EARNINGS_KEY, "list", state],
    queryFn: ({ pageParam, signal }) =>
      unwrap(
        api.GET("/api/v1/provider/earnings", {
          params: {
            query: {
              limit: PER_PAGE,
              ...(state ? { state } : {}),
              ...(pageParam ? { cursor: pageParam } : {}),
            },
          },
          signal,
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.page.next_cursor,
    ...FRESH,
  });
}

export function saveBankAccount(body: BankAccountInput) {
  return unwrap(api.PUT("/api/v1/provider/payout-details", { body }));
}
