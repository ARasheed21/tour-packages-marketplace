import { QueryClient } from "@tanstack/react-query";

import { isTemporary } from "@/api/errors";

/** After 1, 2, 4 and 8 seconds. The hosted API sleeps when idle and needs a moment to start. */
const MAX_RETRIES = 4;

function shouldRetry(failureCount: number, error: unknown): boolean {
  return failureCount < MAX_RETRIES && isTemporary(error);
}

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { staleTime: 30_000, retry: shouldRetry, refetchOnWindowFocus: false },
      mutations: { retry: false },
    },
  });
}
