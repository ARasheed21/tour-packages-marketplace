import { QueryClient } from "@tanstack/react-query";

import { isTemporary, WAKE_UP_WAITS_MS } from "@/api/errors";

function shouldRetry(failureCount: number, error: unknown): boolean {
  return failureCount < WAKE_UP_WAITS_MS.length && isTemporary(error);
}

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        retry: shouldRetry,
        retryDelay: (failureCount) => WAKE_UP_WAITS_MS[failureCount] ?? 8000,
        refetchOnWindowFocus: false,
      },
      mutations: { retry: false },
    },
  });
}
